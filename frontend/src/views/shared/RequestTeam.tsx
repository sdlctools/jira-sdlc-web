import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { TeamChange, TeamRef } from "../../api/teams";

type Props = { team: TeamRef | null; changes: TeamChange[]; testId: string };

/**
 * **A backlog request's team** (JSW-61): its name, or what its runs use without one (the station's default team, else
 * the built-in default), then its changes, oldest first: from → to, by whom and when. On the request's panel and on
 * the issue view of every issue planned from it.
 */
export default function RequestTeam({ team, changes, testId }: Props) {
  const { t, i18n } = useTranslation();
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const name = (n: string | null) => n ?? t("teams.none");
  return (
    <Stack sx={{ gap: 0.5 }} data-testid={testId}>
      {team === null
        ? <span data-testid={`${testId}-name`}>{t("teams.requestNone")}</span>
        : <Box component="span" dir="ltr" sx={{ fontWeight: 600 }} data-testid={`${testId}-name`}>{team.name}</Box>}
      {changes.length > 0 && (
        <Box>
          <Typography variant="caption" component="p" sx={{ color: "text.secondary", m: 0 }}>{t("teams.changes")}</Typography>
          <Box component="ol" sx={{ m: 0, paddingInlineStart: 3 }} data-testid={`${testId}-changes`}>
            {changes.map((change, i) => (
              <Typography component="li" variant="body2" key={`${change.at}:${i}`}>
                {t("teams.change", { from: name(change.from), to: name(change.to), by: change.by, when: when(change.at) })}
              </Typography>
            ))}
          </Box>
        </Box>
      )}
    </Stack>
  );
}
