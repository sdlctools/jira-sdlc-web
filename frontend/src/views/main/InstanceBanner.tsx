import { useContext } from "react";
import { useTranslation } from "react-i18next";

import { InlineAlert } from "../../design-system/components/feedback";
import { AuthContext } from "../auth/AuthProvider";

/** **This app is an instance** (JSW-29): said above every screen, with the one worktree it acts on. Nothing on the main
 * app. */
export default function InstanceBanner() {
  const { t } = useTranslation();
  const session = useContext(AuthContext)?.session ?? null;
  if (session === null || session.instance === null) return null;
  return (
    <InlineAlert severity="info" dense detail={session.own ?? undefined} testId="layout-instance-banner">
      {t("instanceGuard.banner", { n: session.instance })}
      {session.own !== null && ` ${t("instanceGuard.own")}`}
    </InlineAlert>
  );
}
