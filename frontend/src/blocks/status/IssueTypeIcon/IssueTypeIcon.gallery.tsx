import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";

import type { GalleryModule } from "../../../design-system/gallery/types";
import type { BlockFamilyId } from "../../families";
import IssueTypeIcon from "./IssueTypeIcon";
import { TYPES } from "./fixtures";

const gallery: GalleryModule<BlockFamilyId> = {
  section: "status",
  title: "IssueTypeIcon",
  demos: [
    {
      name: "Every type seen",
      render: () => (
        <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: "wrap" }}>
          {TYPES.map((type) => (
            <Box key={type} component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5 }}>
              <IssueTypeIcon type={type} testId={`gallery-issue-type-${type}`} />
              {type}
            </Box>
          ))}
        </Stack>
      ),
    },
  ],
};

export default gallery;
