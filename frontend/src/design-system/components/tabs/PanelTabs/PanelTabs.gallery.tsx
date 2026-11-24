import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import PanelTabs, { type PanelTab, type PanelTabsProps } from "./PanelTabs";
import { tabPanelProps } from "./panelIds";

const PANEL_TABS: PanelTab[] = [
  { id: "details", label: "Details" },
  { id: "history", label: "History" },
  { id: "import", label: "Import" },
  { id: "export", label: "Export" },
  { id: "sharing", label: "Sharing" },
];

const live = (tabs: PanelTab[], initial: string, props: Partial<PanelTabsProps> = {}) => (
  <Box sx={{ maxWidth: 420 }}>
    <WithState initial={initial}>
      {(value, setValue) => (
        <>
          <PanelTabs tabs={tabs} value={value} onChange={setValue} ariaLabel="Panel" testId="gallery-tabs" {...props} />
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ p: 1 }}
            {...(props.idPrefix === undefined ? {} : tabPanelProps(props.idPrefix, value))}
          >
            The {value} tab's content.
          </Typography>
        </>
      )}
    </WithState>
  </Box>
);

const gallery: GalleryModule = {
  section: "tabs",
  title: "PanelTabs",
  demos: [
    { name: "Compact, full width — a side panel", render: () => live(PANEL_TABS, "details") },
    {
      name: "Each tab naming its panel (idPrefix)",
      render: () => live(PANEL_TABS, "history", { idPrefix: "gallery-linked" }),
    },
    {
      name: "A disabled tab",
      render: () => live([...PANEL_TABS.slice(0, 2), { id: "billing", label: "Billing", disabled: true }, PANEL_TABS[4]], "details"),
    },
    {
      name: "Tall — a dialog's strip",
      render: () =>
        live(
          [
            { id: "general", label: "General" },
            { id: "members", label: "Members" },
            { id: "advanced", label: "Advanced" },
          ],
          "general",
          { size: "tall" },
        ),
    },
    {
      name: "Vertical — a sidebar of sections (the theme editor's)",
      render: () => (
        <Box sx={{ display: "flex", maxWidth: 420 }}>
          <WithState initial="light">
            {(value, setValue) => (
              <>
                <PanelTabs
                  tabs={[
                    { id: "theme", label: "Theme" },
                    { id: "light", label: "Palette — light" },
                    { id: "dark", label: "Palette — dark" },
                    { id: "typography", label: "Typography" },
                  ]}
                  value={value}
                  onChange={setValue}
                  orientation="vertical"
                  ariaLabel="Sections"
                  idPrefix="gallery-vertical"
                  testId="gallery-tabs-vertical"
                />
                <Typography variant="body2" color="text.secondary" sx={{ p: 2 }} {...tabPanelProps("gallery-vertical", value)}>
                  The {value} section's fields.
                </Typography>
              </>
            )}
          </WithState>
        </Box>
      ),
    },
    {
      name: "Link tabs, sized to their words — a routed strip",
      render: () => (
        <PanelTabs
          ariaLabel="Settings"
          value="storage"
          fullWidth={false}
          tabs={[
            { id: "export", label: "Export", link: { href: "#export" } },
            { id: "import", label: "Import", link: { href: "#import" } },
            { id: "storage", label: "Storage", link: { href: "#storage" } },
            { id: "appearance", label: "Appearance", link: { href: "#appearance" } },
          ]}
          testId="gallery-tabs-links"
        />
      ),
    },
  ],
};

export default gallery;
