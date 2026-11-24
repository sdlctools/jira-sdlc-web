import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import ProgressLine from "./ProgressLine";

const gallery: GalleryModule = {
  section: "states",
  title: "ProgressLine",
  demos: [
    {
      name: "Determinate, primary",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <ProgressLine value={42} label="Import progress" caption="Writing 420 of 1,000 orders…" testId="gallery-progress-line" />
        </Box>
      ),
    },
    {
      name: "Success — a coverage bar",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <ProgressLine value={76} color="success" label="Course done" caption="76% of the lessons done" testId="gallery-progress-line-success" />
        </Box>
      ),
    },
    {
      name: "Indeterminate, its caption announced as it changes (announce)",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <ProgressLine label="Import progress" caption="Importing…" announce testId="gallery-progress-line-announced" />
        </Box>
      ),
    },
    {
      name: "Indeterminate, no caption",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <ProgressLine label="Reading the file" testId="gallery-progress-line-indeterminate" />
        </Box>
      ),
    },
  ],
};

export default gallery;
