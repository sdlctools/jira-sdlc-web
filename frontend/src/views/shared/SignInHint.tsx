import { useContext } from "react";
import { Link as RouterLink, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import { AuthContext } from "../auth/AuthProvider";

type Props = {
  /** What signing in allows here, as the link's words ("Sign in to start, stop, tear down or wipe."). */
  text: string;
  testId: string;
};

/**
 * **Why a panel's actions are off** (JSW-25): every write needs a staff user, so a panel shows its actions disabled and
 * this under them. Signed out, it links to the sign-in and says which address the page is on: a sign-in holds for one
 * address (`localhost:8790` and `127.0.0.1:8790` are two, to the browser's cookies), so a sign-in on the other doesn't
 * count here. Signed in without staff, it says so. Nothing for staff, or while the session loads.
 */
export default function SignInHint({ text, testId }: Props) {
  const { t } = useTranslation();
  const session = useContext(AuthContext)?.session ?? null;
  const location = useLocation();
  if (session === null || (session.authenticated && session.is_staff)) return null;
  if (session.authenticated) {
    return (
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={testId}>
        {t("auth.hint.notStaff", { username: session.username })}
      </Typography>
    );
  }
  const next = `${location.pathname}${location.search}`;
  return (
    <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={testId}>
      <Link component={RouterLink} to={`/login?next=${encodeURIComponent(next)}`} data-testid={`${testId}-sign-in`}>{text}</Link>{" "}
      {t("auth.hint.host")} <span dir="ltr" data-testid={`${testId}-host`}>{window.location.host}</span>
    </Typography>
  );
}
