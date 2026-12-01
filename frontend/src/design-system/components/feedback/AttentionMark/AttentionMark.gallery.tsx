import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import AttentionMark from "./AttentionMark";
import { attentionEdge } from "./attention";

const gallery: GalleryModule = {
  section: "feedback",
  title: "AttentionMark",
  demos: [
    { name: "Small", render: () => <AttentionMark label="Needs you" testId="gallery-attention" /> },
    { name: "Medium", render: () => <AttentionMark label="Needs you" size="medium" testId="gallery-attention-medium" /> },
    {
      name: "With its edge",
      render: () => (
        <Box sx={(theme) => ({ ...attentionEdge(theme), paddingInlineStart: 1.5, py: 1 })}>
          <Stack direction="row" sx={{ gap: 1, alignItems: "center" }}>
            <AttentionMark label="Needs you" testId="gallery-attention-edge" />
            <Typography variant="body2" dir="auto">מותר להריץ את הבדיקות?</Typography>
          </Stack>
        </Box>
      ),
    },
  ],
};

export default gallery;
