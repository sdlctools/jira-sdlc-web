import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../gallery/types";
import KeyValueList from "./KeyValueList";

const gallery: GalleryModule = {
  section: "lists",
  title: "KeyValueList",
  demos: [
    {
      name: "A few facts — a long value wraps",
      render: () => (
        <Box sx={{ maxWidth: 320 }}>
          <KeyValueList
            rows={[
              { id: "project", label: "Project", value: "Website relaunch — the landing page, the pricing table and every sign-up form", dir: "ltr" },
              { id: "date", label: "Due", value: "2026-12-03", dir: "ltr" },
              { id: "budget", label: "Budget", value: "12,500", dir: "ltr" },
            ]}
            testId="gallery-key-values"
          />
        </Box>
      ),
    },
    {
      name: "A reader's words (Hebrew values, switch to RTL)",
      render: () => (
        <Box sx={{ maxWidth: 320 }}>
          <KeyValueList
            rows={[
              { id: "name", label: "Name", value: "דוח רבעוני", dir: "auto" },
              { id: "note", label: "Note", value: "לשלוח עד יום חמישי", dir: "auto" },
            ]}
            testId="gallery-key-values-he"
          />
        </Box>
      ),
    },
  ],
};

export default gallery;
