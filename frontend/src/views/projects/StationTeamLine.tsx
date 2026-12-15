import { useTranslation } from "react-i18next";
import { Link as RouterLink } from "react-router";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import { getTeams } from "../../api/teams";
import { InlineAlert } from "../../design-system/components/feedback";
import { SettingsSection } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";

/**
 * **What a project's runs run with** (Setup → Workers, JSW-61): one read-only line naming this station's default team,
 * or the built-in default without one, and a link to Settings → Teams, where teams are made. A run takes its role's
 * profile from its request's team first; a project sets nothing of its own.
 */
export default function StationTeamLine({ testId }: { testId: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getTeams(), "teams");
  const data = loaded.data;
  const team = data?.teams.find((one) => one.id === data.default) ?? null;
  return (
    <SettingsSection title={t("setup.workers.title")} testId={testId}>
      {loaded.loading ? (
        <LoadingLine testId={`${testId}-loading`}>{t("setup.workers.loading")}</LoadingLine>
      ) : data === undefined ? (
        <InlineAlert severity="error" testId={`${testId}-error`}>{t("setup.workers.error")}</InlineAlert>
      ) : (
        <Typography variant="body2" data-testid={`${testId}-line`}>
          {team === null ? t("setup.workers.builtin") : (
            <>
              {t("setup.workers.team")}{" "}
              <Box component="strong" dir="ltr" data-testid={`${testId}-name`}>{team.name}</Box>.
            </>
          )}{" "}
          <Link component={RouterLink} to="/settings/teams">{t("setup.workers.manage")}</Link>
        </Typography>
      )}
    </SettingsSection>
  );
}
