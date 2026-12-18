import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import { LabelChip } from "../../tables";
import DisclosureRow from "./DisclosureRow";

const files = (n: number) => Array.from({ length: n }, (_, i) => <Typography key={i} variant="body2" dir="ltr">{`src/part-${i + 1}.ts`}</Typography>);

const gallery: GalleryModule = {
  section: "lists",
  title: "DisclosureRow",
  demos: [
    {
      name: "An outline of folders — counts and chips at the end",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <DisclosureRow title={<span dir="ltr">backend/</span>} meta={<><Typography variant="caption">12</Typography><LabelChip label="A" tone="success" name="Added" /></>} testId="gallery-disclosure-backend">
            {files(4)}
          </DisclosureRow>
          <DisclosureRow title={<span dir="ltr">frontend/</span>} meta={<Typography variant="caption">3</Typography>} defaultExpanded testId="gallery-disclosure-frontend">
            {files(3)}
          </DisclosureRow>
          <DisclosureRow title={<span dir="ltr">docs/a-very-long-folder-name-that-runs-past-the-row/</span>} meta={<Typography variant="caption">1</Typography>} testId="gallery-disclosure-long">
            {files(1)}
          </DisclosureRow>
        </Box>
      ),
    },
    {
      name: "A report behind its name (Hebrew, switch to RTL)",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <DisclosureRow title="דוח המצב" testId="gallery-disclosure-he">
            <Typography variant="body2" dir="auto">הכול רץ כרגיל.</Typography>
          </DisclosureRow>
        </Box>
      ),
    },
  ],
};

export default gallery;
