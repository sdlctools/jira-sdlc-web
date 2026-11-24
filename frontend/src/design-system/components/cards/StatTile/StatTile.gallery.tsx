import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import { StateBadge } from "../../feedback";
import StatTile from "./StatTile";

const grid = { display: "grid", gap: 1.5, gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))" } as const;

const gallery: GalleryModule = {
  section: "cards",
  title: "StatTile",
  demos: [
    {
      name: "Figures only",
      render: () => (
        <Box sx={grid}>
          <StatTile label="Plans" value="1" testId="gallery-stat-plans" />
          <StatTile label="Attempts" value="9" testId="gallery-stat-attempts" />
          <StatTile label="Worker time" value="1 h 33 m" testId="gallery-stat-time" />
        </Box>
      ),
    },
    {
      name: "With a breakdown, each opening its rows",
      render: () => (
        <Box sx={grid}>
          <StatTile
            label="Turns"
            value="7"
            detail={<><StateBadge state="done" label="5 succeeded" variant="text" size="small" testId="gallery-stat-turns-done" /><StateBadge state="failed" label="2 failed" variant="text" size="small" testId="gallery-stat-turns-failed" /></>}
            onOpen={() => {}}
            testId="gallery-stat-turns"
          />
          <StatTile
            label="Reviews"
            value="7"
            detail={<><StateBadge state="done" label="5 accept" variant="text" size="small" testId="gallery-stat-rev-a" /><StateBadge state="waiting" label="2 changes" variant="text" size="small" testId="gallery-stat-rev-c" /></>}
            link={{ href: "#reviews" }}
            testId="gallery-stat-reviews"
          />
        </Box>
      ),
    },
    {
      name: "A line of detail, a long label",
      render: () => (
        <Box sx={grid}>
          <StatTile label="Permission requests answered by the human" value="51" detail="12 by a rule" testId="gallery-stat-long" />
        </Box>
      ),
    },
    {
      name: "Hebrew label",
      render: () => (
        <Box sx={grid}>
          <StatTile label="תורות" value="9" detail="9 הצליחו" onOpen={() => {}} testId="gallery-stat-he" />
        </Box>
      ),
    },
  ],
};

export default gallery;
