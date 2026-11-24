import Stack from "@mui/material/Stack";

import type { GalleryModule } from "../../../design-system/gallery/types";
import type { BlockFamilyId } from "../../families";
import IssueStatusChip from "./IssueStatusChip";
import { STATUSES } from "./fixtures";

const gallery: GalleryModule<BlockFamilyId> = {
  section: "status",
  title: "IssueStatusChip",
  demos: [
    {
      name: "Every status seen",
      render: () => (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: "wrap" }}>
          {STATUSES.map((s) => <IssueStatusChip key={s} status={s} testId={`gallery-issue-status-${s}`} />)}
        </Stack>
      ),
    },
    { name: "A Hebrew status", render: () => <IssueStatusChip status="בביצוע" testId="gallery-issue-status-he" /> },
  ],
};

export default gallery;
