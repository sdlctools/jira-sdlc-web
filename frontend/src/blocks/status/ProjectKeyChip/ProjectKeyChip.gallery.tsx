import Stack from "@mui/material/Stack";

import type { GalleryModule } from "../../../design-system/gallery/types";
import type { BlockFamilyId } from "../../families";
import ProjectKeyChip from "./ProjectKeyChip";
import { PROJECTS } from "./fixtures";

const gallery: GalleryModule<BlockFamilyId> = {
  section: "status",
  title: "ProjectKeyChip",
  demos: [
    {
      name: "Every slot (the ninth repeats the first)",
      render: () => (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap" }}>
          {PROJECTS.map((p) => <ProjectKeyChip key={p.key} projectKey={p.key} name={p.name} slot={p.slot} testId={`gallery-key-${p.key}`} />)}
        </Stack>
      ),
    },
    { name: "No slot", render: () => <ProjectKeyChip projectKey="NEW" name="Not in the workspace" testId="gallery-key-none" /> },
  ],
};

export default gallery;
