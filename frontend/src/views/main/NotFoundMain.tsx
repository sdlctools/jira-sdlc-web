import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";

import ScreenHeader from "../shared/ScreenHeader";

/** Any address no route answers: inside the shell, so the sidebar is still there to leave by. */
export default function NotFoundMain() {
  const { t } = useTranslation();
  return (
    <>
      <ScreenHeader title={t("pages.notFound")} />
      <Typography sx={{ color: "text.secondary", mb: 2 }}>{t("notFound.message")}</Typography>
      <Button variant="contained" component={RouterLink} to="/">
        {t("notFound.home")}
      </Button>
    </>
  );
}
