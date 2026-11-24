import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import DurationText from "./DurationText";

const gallery: GalleryModule = {
  section: "feedback",
  title: "DurationText",
  demos: [
    {
      name: "Finished spans",
      render: () => (
        <Stack sx={{ gap: 0.5 }}>
          <DurationText start={0} end={45_000} testId="gallery-duration-45s" />
          <DurationText start={0} end={252_000} testId="gallery-duration-4m" />
          <DurationText start={0} end={3_780_000} testId="gallery-duration-1h" />
          <DurationText start={0} end={187_200_000} testId="gallery-duration-2d" />
        </Stack>
      ),
    },
    {
      name: "Still running — counts up (משך)",
      render: () => (
        <Stack direction="row" sx={{ gap: 1, alignItems: "baseline" }}>
          <Typography variant="body2">משך</Typography>
          <DurationText start={Date.now() - 65_000} end={null} testId="gallery-duration-running" />
        </Stack>
      ),
    },
  ],
};

export default gallery;
