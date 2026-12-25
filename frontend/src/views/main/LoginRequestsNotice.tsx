import { Link as RouterLink, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";

import { InlineAlert } from "../../design-system/components/feedback";
import { allowPath, useLoginRequests } from "../auth/useLoginRequests";

/**
 * **A session asks to sign in** (backlog item 49): said above every screen while a request waits, so its link isn't the
 * only way to it. It only opens the request's page (or Waiting on you, for several): allowing is done there, beside
 * what is asked for and the check code. Nothing on that page itself, nor without a staff user.
 */
export default function LoginRequestsNotice() {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const requests = useLoginRequests() ?? [];
  if (requests.length === 0 || pathname.startsWith("/allow/") || pathname === "/waiting") return null;
  const [first] = requests;
  const one = requests.length === 1;
  return (
    <InlineAlert
      severity="info"
      dense
      action={
        <Button color="inherit" size="small" component={RouterLink} to={one ? allowPath(first.id) : "/waiting"} data-testid="login-requests-notice-open">
          {t("loginRequest.notice.open")}
        </Button>
      }
      testId="login-requests-notice"
    >
      {one ? (
        <>
          {first.label === "" ? t("loginRequest.notice.unnamed") : t("loginRequest.notice.named", { label: first.label })}{" "}
          {t("loginRequest.checkCode")}: <Box component="span" dir="ltr" sx={{ fontFamily: "monospace", fontWeight: 600 }}>{first.check}</Box>
        </>
      ) : t("loginRequest.notice.several", { count: requests.length })}
    </InlineAlert>
  );
}
