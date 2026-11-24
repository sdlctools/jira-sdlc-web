import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import SplitPanes from "./SplitPanes";

const pane = (words: string) => (
  <Box sx={{ p: 2 }}>
    <Typography variant="body2">{words}</Typography>
  </Box>
);

const gallery: GalleryModule<PatternSectionId> = {
  section: "panels",
  title: "SplitPanes",
  demos: [
    {
      name: "Three panes — drag a separator, or focus it and use the arrow keys",
      render: () => (
        <Box sx={{ height: 240, border: "1px solid", borderColor: "divider" }}>
          <SplitPanes
            start={pane("תוכניות — plans")}
            middle={pane("The timeline takes the room that is left.")}
            end={pane("The inspector, when something is selected.")}
            startSeparatorLabel="Resize start pane"
            endSeparatorLabel="Resize end pane"
            testId="gallery-panes-three"
          />
        </Box>
      ),
    },
    {
      name: "Two panes, widths stored",
      render: () => (
        <Box sx={{ height: 200, border: "1px solid", borderColor: "divider" }}>
          <SplitPanes
            start={pane("A list.")}
            middle={pane("Its detail.")}
            startWidth={220}
            startSeparatorLabel="Resize list"
            endSeparatorLabel="Resize detail"
            storageKey="gallery-panes-two"
            testId="gallery-panes-two"
          />
        </Box>
      ),
    },
  ],
};

export default gallery;
