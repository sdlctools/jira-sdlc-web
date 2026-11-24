import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import StatusTimeline from "./StatusTimeline";

const STATES = { done: "done", running: "running", failed: "failed", warning: "done, with something to check", waiting: "waiting" };

const gallery: GalleryModule = {
  section: "lists",
  title: "StatusTimeline",
  demos: [
    {
      name: "A pipeline under way (vertical)",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <StatusTimeline
            ariaLabel="Build stages"
            stateLabels={STATES}
            items={[
              { id: "fetch", label: "Fetch", state: "done", detail: "3 of 3 files" },
              { id: "check", label: "Check", state: "warning", detail: "1 file needs a look" },
              { id: "build", label: "Build", state: "running", detail: "1 of 3 files" },
              { id: "publish", label: "Publish", state: "waiting" },
            ]}
            testId="gallery-status-timeline"
          />
        </Box>
      ),
    },
    {
      name: "Across the page (horizontal)",
      render: () => (
        <Box sx={{ maxWidth: 720 }}>
          <StatusTimeline
            ariaLabel="Build stages, across"
            orientation="horizontal"
            stateLabels={STATES}
            items={[
              { id: "fetch", label: "Fetch", state: "done", detail: "3 of 3 files" },
              { id: "check", label: "בדיקה", state: "warning", detail: "1 file needs a look" },
              { id: "build", label: "Build", state: "running", detail: "1 of 3 files" },
              { id: "test", label: "Test", state: "waiting" },
              { id: "publish", label: "Publish", state: "waiting" },
            ]}
            testId="gallery-status-timeline-horizontal"
          />
        </Box>
      ),
    },
    {
      name: "A failed stage",
      render: () => (
        <Box sx={{ maxWidth: 360 }}>
          <StatusTimeline
            ariaLabel="Import stages"
            stateLabels={STATES}
            items={[
              { id: "read", label: "Read", state: "done" },
              { id: "convert", label: "Convert", state: "failed", detail: "row 12: not a date" },
              { id: "save", label: "Save", state: "waiting" },
            ]}
            testId="gallery-status-timeline-failed"
          />
        </Box>
      ),
    },
  ],
};

export default gallery;
