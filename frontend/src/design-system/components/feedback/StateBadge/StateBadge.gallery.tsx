import Stack from "@mui/material/Stack";

import type { GalleryModule } from "../../../gallery/types";
import StateBadge from "./StateBadge";
import type { StateBadgeState } from "./states";

const STATES: { state: StateBadgeState; label: string }[] = [
  { state: "done", label: "Done" },
  { state: "running", label: "Running" },
  { state: "failed", label: "Failed" },
  { state: "waiting", label: "Waiting" },
  { state: "cancelled", label: "Cancelled" },
  { state: "idle", label: "Idle" },
];

const gallery: GalleryModule = {
  section: "feedback",
  title: "StateBadge",
  demos: [
    {
      name: "Every state, as chips",
      render: () => (
        <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1 }}>
          {STATES.map(({ state, label }) => (
            <StateBadge key={state} state={state} label={label} testId={`gallery-state-${state}`} />
          ))}
        </Stack>
      ),
    },
    {
      name: "Text and icon variants, with a Hebrew label",
      render: () => (
        <Stack direction="row" sx={{ flexWrap: "wrap", gap: 2, alignItems: "center" }}>
          <StateBadge state="running" label="פועל" variant="text" testId="gallery-state-text" />
          <StateBadge state="done" label="Done" variant="icon" testId="gallery-state-icon" />
          <StateBadge state="waiting" label="Waiting" size="medium" testId="gallery-state-medium" />
        </Stack>
      ),
    },
  ],
};

export default gallery;
