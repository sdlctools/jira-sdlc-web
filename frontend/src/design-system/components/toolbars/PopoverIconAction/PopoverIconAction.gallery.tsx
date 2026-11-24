import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import NotificationsRoundedIcon from "@mui/icons-material/NotificationsRounded";

import type { GalleryModule } from "../../../gallery/types";
import PopoverIconAction from "./PopoverIconAction";

const body = (close: () => void) => (
  <Box sx={{ p: 2 }}>
    <Typography variant="body2" sx={{ mb: 1 }}>The popover's body is the caller's.</Typography>
    <Button size="small" onClick={close}>Close</Button>
  </Box>
);

const gallery: GalleryModule = {
  section: "toolbars",
  title: "PopoverIconAction",
  demos: [
    {
      name: "With a count, none, and over the cap",
      render: () => (
        <Stack direction="row" sx={{ gap: 2 }}>
          <PopoverIconAction label="Notifications, 3 waiting" icon={<NotificationsRoundedIcon fontSize="small" />} count={3} testId="gallery-popover-3">{body}</PopoverIconAction>
          <PopoverIconAction label="Notifications" icon={<NotificationsRoundedIcon fontSize="small" />} testId="gallery-popover-0">{body}</PopoverIconAction>
          <PopoverIconAction label="Notifications, 120 waiting" icon={<NotificationsRoundedIcon fontSize="small" />} count={120} testId="gallery-popover-120">{body}</PopoverIconAction>
        </Stack>
      ),
    },
  ],
};

export default gallery;
