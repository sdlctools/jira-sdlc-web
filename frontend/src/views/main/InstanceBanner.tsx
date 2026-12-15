import { useTranslation } from "react-i18next";
import Button from "@mui/material/Button";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";

import { InlineAlert } from "../../design-system/components/feedback";
import { useInstanceSite } from "../auth/AuthProvider";

/**
 * **This app is an instance** (JSW-126): said above every screen, naming the station it runs on, that it is a copy
 * which never writes to the real world, and where the real actions live (a link to the station's main app). Nothing
 * on the main app.
 */
export default function InstanceBanner() {
  const { t } = useTranslation();
  const site = useInstanceSite();
  if (site === null) return null;
  return (
    <InlineAlert
      severity="warning"
      dense
      title={t("instanceGuard.bannerTitle", { n: site.n, station: site.station })}
      action={
        site.mainUrl !== "" ? (
          <Button color="inherit" size="small" href={site.mainUrl} endIcon={<OpenInNewRoundedIcon />} data-testid="layout-instance-banner-main">
            {t("instanceGuard.openMain")}
          </Button>
        ) : undefined
      }
      testId="layout-instance-banner"
    >
      {t("instanceGuard.banner")}
    </InlineAlert>
  );
}
