import { useTranslation } from "react-i18next";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import { useInstanceSite } from "../auth/AuthProvider";

type Props = {
  /** The server's reason this app doesn't act here (a row's `read_only`): "" shows nothing. */
  reason: string;
  /** The words, when not the row's hint ("Instance 121 on pc1 is a copy: do this in the main app."). */
  text?: string;
  /** Where in the main app the real action lives (`/issues/KEY`, …); the main app's home when not given. */
  path?: string;
  /** Its words when no `text`: the row's hint, or the QA tab's ("QA here starts nothing"). */
  kind?: "hint" | "qa";
  testId: string;
};

/**
 * **Why a row's actions are off on an instance** (JSW-126): an instance's app never writes to the real world, so its
 * rows keep their actions, disabled, with this under them: the station it runs on, and a link to the main app there,
 * where the real action lives. The server's own reason is its tooltip.
 */
export default function InstanceCopyHint({ reason, text, path = "", kind = "hint", testId }: Props) {
  const { t } = useTranslation();
  const site = useInstanceSite();
  if (reason === "") return null;
  return (
    <Typography variant="body2" sx={{ color: "text.secondary" }} title={reason} data-testid={testId}>
      {text ?? t(`instanceGuard.${kind}`, { n: site?.n ?? "", station: site?.station ?? "" })}
      {site !== null && site.mainUrl !== "" && (
        <>
          {" "}
          <Link href={`${site.mainUrl}${path}`} dir="ltr" data-testid={`${testId}-main`}>
            {t("instanceGuard.openMain")}
          </Link>
        </>
      )}
    </Typography>
  );
}
