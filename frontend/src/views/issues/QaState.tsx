import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { IssueQa } from "../../api/types";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { isQaOutcome, QA_BADGE } from "../projects/qaState";

type Props = {
  qa: IssueQa;
  /** With the reviewer's hold under it, when QA required holds it now. */
  withHold?: boolean;
  testId: string;
};

/**
 * **The issue's QA, in a line** (JSW-51, `work.qa`): its mode (and the level that set it), then the current word: the
 * latest QA run's outcome and marker, or what the latest executor run's end said (QA: none, because …; no browser on
 * this station; no plan; off; refused; a QA run queued). With `withHold`, while QA is required and holds the reviewer,
 * an alert says why.
 */
export default function QaStateLine({ qa, withHold = false, testId }: Props) {
  const { t } = useTranslation();
  const mode = t(`qa.policy.mode.${qa.mode}`);
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <Typography variant="body2" component="span" data-testid={`${testId}-mode`}>
          {qa.from === "" ? mode : t("qa.state.modeFrom", { mode, from: t(`qa.state.from.${qa.from}`) })}
        </Typography>
        <Typography variant="body2" component="span" aria-hidden>·</Typography>
        <Current qa={qa} testId={`${testId}-current`} />
      </Stack>
      {qa.mode !== "off" && !qa.station_enabled && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-station-off`}>
          {t("qa.state.stationOff", { station: qa.station })}{" "}
          <Link component={RouterLink} to="/settings/qa">{t("qa.state.settingsLink")}</Link>
        </Typography>
      )}
      {withHold && qa.hold !== null && qa.hold !== "" && (
        <InlineAlert severity="warning" title={t("qa.state.holdTitle")} testId={`${testId}-hold`}>
          <span dir="auto">{qa.hold}</span>
        </InlineAlert>
      )}
    </Stack>
  );
}

function Current({ qa, testId }: { qa: IssueQa; testId: string }) {
  const { t } = useTranslation();
  const said = qa.executor;
  const text = (words: string) => (
    <Typography variant="body2" component="span" dir="auto" data-testid={testId}>{words}</Typography>
  );
  if (qa.current === "run" && qa.run !== null) {
    const run = qa.run;
    if (isQaOutcome(run.outcome)) {
      return (
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={testId}>
          <StateBadge state={QA_BADGE[run.outcome]} label={t(`instances.qa.outcome.${run.outcome}`)} size="small" testId={`${testId}-badge`} />
          <Typography variant="body2" component="span" dir="auto">{t("qa.state.run", { marker: run.marker, id: run.id })}</Typography>
        </Stack>
      );
    }
    if (run.status === "queued" || run.status === "running") return text(t(`qa.state.live.${run.status}`, { id: run.id }));
    if (run.outcome === "context_limit") return text(t("qa.state.ended", { id: run.id, status: t("setup.runs.contextLimit.reached") }));
    return text(t("qa.state.ended", { id: run.id, status: t(`setup.runs.status.${run.status}`) }) + (run.error !== "" ? `: ${run.error}` : ""));
  }
  switch (qa.current) {
    case "queued":
      return text(t("qa.state.queued", { id: said?.run ?? "?" }));
    case "none":
      return text(t("qa.state.none", { reason: said?.reason ?? "" }));
    case "no_browser":
      return text(t("qa.state.noBrowser", { station: said?.station || qa.station }));
    case "no_plan":
      return text(t("qa.state.noPlan", { reason: said?.reason || t("qa.state.noPlanDefault") }));
    case "off":
      return text(t("qa.state.off"));
    case "refused":
      return text(t("qa.state.refused", { reason: said?.reason ?? "" }));
    default:
      return text(t("qa.state.unknown"));
  }
}
