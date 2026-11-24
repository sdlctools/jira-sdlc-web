import CheckCircleOutlineRoundedIcon from "@mui/icons-material/CheckCircleOutlineRounded";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import { useTranslation } from "react-i18next";

import ScreenHeader from "../shared/ScreenHeader";

const FEATURES = ["shell", "languages", "themes", "accessibility", "tests"] as const;

/** **About** (`/about`) — a single-entry folder's screen: one row in the sidebar, under the folder's name. */
export default function AboutMain() {
  const { t } = useTranslation();
  return (
    <>
      <ScreenHeader title={t("pages.about")} subtitle={t("about.intro")} />
      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography component="h2" variant="h3" id="about-features">
          {t("about.features.title")}
        </Typography>
        <List aria-labelledby="about-features">
          {FEATURES.map((feature) => (
            <ListItem key={feature} disableGutters>
              <ListItemIcon sx={{ minWidth: 36, color: "success.main" }}>
                <CheckCircleOutlineRoundedIcon fontSize="small" />
              </ListItemIcon>
              <ListItemText primary={t(`about.features.${feature}`)} />
            </ListItem>
          ))}
        </List>
      </Paper>
    </>
  );
}
