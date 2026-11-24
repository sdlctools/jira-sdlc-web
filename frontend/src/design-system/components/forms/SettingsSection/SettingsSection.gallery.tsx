import TextField from "@mui/material/TextField";

import type { GalleryModule } from "../../../gallery/types";
import SwitchField from "../SwitchField/SwitchField";
import SettingsSection from "./SettingsSection";

const gallery: GalleryModule = {
  section: "forms",
  title: "SettingsSection",
  demos: [
    {
      name: "A heading over its fields",
      render: () => (
        <SettingsSection title="Name" testId="gallery-settings-section">
          <TextField size="small" label="Name" defaultValue="Website relaunch" fullWidth />
        </SettingsSection>
      ),
    },
    {
      name: "With a description",
      render: () => (
        <SettingsSection title="Notifications" description="Who hears about a change to this project, and when." testId="gallery-settings-section-desc">
          <SwitchField label="Play chances" checked onChange={() => {}} testId="gallery-settings-chances" />
        </SettingsSection>
      ),
    },
    {
      name: "Folded, its summary beside the title",
      render: () => (
        <SettingsSection
          title="Sync"
          description="The plan sets how many workers run and how often."
          fold={{ summary: "Standard · 2 workers · every 5 min" }}
          testId="gallery-settings-section-fold"
        >
          <TextField size="small" label="Depth" defaultValue="20" fullWidth />
        </SettingsSection>
      ),
    },
    {
      name: "Folding, open at first",
      render: () => (
        <SettingsSection title="Sync" fold={{ summary: "Standard · every 5 min", defaultExpanded: true }} testId="gallery-settings-section-open">
          <TextField size="small" label="Depth" defaultValue="20" fullWidth />
        </SettingsSection>
      ),
    },
  ],
};

export default gallery;
