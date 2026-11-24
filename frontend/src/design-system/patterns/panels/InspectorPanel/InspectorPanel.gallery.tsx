import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import type { PatternSectionId } from "../../sections";
import SplitPanes from "../SplitPanes/SplitPanes";
import InspectorPanel from "./InspectorPanel";

const gallery: GalleryModule<PatternSectionId> = {
  section: "panels",
  title: "InspectorPanel",
  demos: [
    {
      name: "Three tabs inside SplitPanes, with a Hebrew title",
      render: () => (
        <WithState initial="overview">
          {(tab, setTab) => (
            <Box sx={{ height: 320, border: "1px solid", borderColor: "divider" }}>
              <SplitPanes
                start={
                  <Box sx={{ p: 2 }}>
                    <Typography variant="body2">Plans</Typography>
                  </Box>
                }
                middle={
                  <Box sx={{ p: 2 }}>
                    <Typography variant="body2">Timeline — choose a turn to inspect it.</Typography>
                  </Box>
                }
                end={
                  <InspectorPanel
                    title="פנייה 35"
                    subtitle="turn t1 · Muse"
                    headerEnd={
                      <Typography variant="caption" sx={{ color: "text.secondary" }}>
                        running
                      </Typography>
                    }
                    tabs={[
                      { id: "overview", label: "Overview", content: <Typography variant="body2">Status, worker and times.</Typography> },
                      { id: "checks", label: "Checks", content: <Typography variant="body2">Every check and its outcome.</Typography> },
                      { id: "reviews", label: "Reviews", content: <Typography variant="body2">Review rounds and verdicts.</Typography> },
                    ]}
                    tab={tab}
                    onTabChange={setTab}
                    onClose={() => {}}
                    closeLabel="Close"
                    ariaLabel="Turn inspector"
                    testId="gallery-inspector"
                  />
                }
                startSeparatorLabel="Resize plan list"
                endSeparatorLabel="Resize inspector"
                testId="gallery-inspector-panes"
              />
            </Box>
          )}
        </WithState>
      ),
    },
    {
      name: "Uncontrolled, no close button",
      render: () => (
        <Box sx={{ height: 240, maxWidth: 380, border: "1px solid", borderColor: "divider" }}>
          <InspectorPanel
            title="Task ui-base"
            tabs={[
              { id: "overview", label: "Overview", content: <Typography variant="body2">The task and its attempts.</Typography> },
              { id: "merges", label: "Merges", content: <Typography variant="body2">Merge runs.</Typography> },
            ]}
            closeLabel="Close"
            ariaLabel="Task inspector"
            testId="gallery-inspector-plain"
          />
        </Box>
      ),
    },
  ],
};

export default gallery;
