import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import { useTranslation } from "react-i18next";

import ScreenHeader from "./ScreenHeader";

/** A screen that has a route and a nav entry but no content yet: its title, and a note saying so. */
export default function PlaceholderScreen({ titleKey }: { titleKey: string }) {
  const { t } = useTranslation();
  return (
    <>
      <ScreenHeader title={t(titleKey)} />
      <Paper variant="outlined" sx={{ p: 3 }}>
        <Typography sx={{ color: "text.secondary" }}>{t("placeholder.notBuilt")}</Typography>
      </Paper>
    </>
  );
}
