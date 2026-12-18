import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import ClampedContent from "./ClampedContent";

const LONG = Array.from({ length: 12 }, (_, i) => `Paragraph ${i + 1}: a reply that runs on, the way an assistant's answer does, long enough to need the fold.`);

const gallery: GalleryModule = {
  section: "lists",
  title: "ClampedContent",
  demos: [
    {
      name: "Long content — clamped, Show more opens it",
      render: () => (
        <Box sx={{ maxWidth: 420 }}>
          <ClampedContent collapsedHeight={100} moreLabel="Show more" lessLabel="Show less" testId="gallery-clamped">
            {LONG.map((line) => <Typography key={line} variant="body2" sx={{ mb: 1 }}>{line}</Typography>)}
          </ClampedContent>
        </Box>
      ),
    },
    {
      name: "Short content — shown whole, no button",
      render: () => (
        <Box sx={{ maxWidth: 420 }}>
          <ClampedContent collapsedHeight={100} moreLabel="Show more" lessLabel="Show less" testId="gallery-clamped-short">
            <Typography variant="body2">One line is never clamped.</Typography>
          </ClampedContent>
        </Box>
      ),
    },
    {
      name: "Open at first, on a sunken background (Hebrew, switch to RTL)",
      render: () => (
        <Box sx={{ maxWidth: 420, bgcolor: "background.sunken", borderRadius: 1, p: 1.5 }}>
          <ClampedContent collapsedHeight={60} moreLabel="Show more" lessLabel="Show less" defaultExpanded testId="gallery-clamped-he">
            {Array.from({ length: 6 }, (_, i) => <Typography key={i} variant="body2" dir="auto">{`שורה ${i + 1}: הודעה ארוכה שנכתבה בעברית ומתקפלת.`}</Typography>)}
          </ClampedContent>
        </Box>
      ),
    },
  ],
};

export default gallery;
