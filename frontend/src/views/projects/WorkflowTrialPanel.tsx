import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import ScienceRoundedIcon from "@mui/icons-material/ScienceRounded";

import type { SetupAction, TrialStep } from "../../api/setup";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { useSetupAction } from "./useSetupAction";

const OUTCOME: Record<TrialStep["outcome"], StateBadgeState> = { moved: "done", already: "done", not_offered: "waiting", error: "failed" };
const RUN: Record<SetupAction["status"], StateBadgeState> = { queued: "waiting", running: "running", done: "done", failed: "failed" };

type Props = { slug: string; initial: SetupAction | null; staff: boolean; ready: boolean; projectKey: string };

/**
 * **The workflow trial** (jst-install 3d): the board has the four status names, but only a real
 * issue shows the workflow lets the executor reach them and the assigner create and delete. It
 * touches a live board (a card appears and goes, teammates may be notified), so it asks first.
 * A status the workflow doesn't offer from where the issue stood is a finding about the board.
 */
export default function WorkflowTrialPanel({ slug, initial, staff, ready, projectKey }: Props) {
  const { t, i18n } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const { action, live, error, busy, start } = useSetupAction(slug, "workflow_trial", initial);
  const steps = (action?.results.steps ?? []) as TrialStep[];
  const when = (v: string | null) => (v === null ? "" : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)));

  return (
    <Box component="section" aria-labelledby="setup-trial-title" data-testid="setup-trial">
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 1 }}>
        <Typography variant="h6" component="h2" id="setup-trial-title">{t("setup.trial.title")}</Typography>
        {action !== null && <StateBadge state={RUN[action.status]} label={t(`setup.actions.status.${action.status}`)} testId="setup-trial-status" />}
        <Box sx={{ flexGrow: 1 }} />
        {staff && (
          <Button variant="outlined" startIcon={<ScienceRoundedIcon />} onClick={() => setConfirming(true)} disabled={!ready || busy || live} data-testid="setup-trial-run">
            {t("setup.trial.run")}
          </Button>
        )}
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 2 }}>{ready ? t("setup.trial.intro") : t("setup.trial.notReady")}</Typography>
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.trial.refused")} testId="setup-trial-refused">
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {action === null ? (
        <Typography sx={{ color: "text.secondary" }} data-testid="setup-trial-none">{t("setup.trial.none")}</Typography>
      ) : (
        <Stack sx={{ gap: 1 }}>
          <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="setup-trial-meta">
            {action.finished !== null ? t("setup.trial.finished", { when: when(action.finished) }) : t(`setup.actions.live.${action.status}`)}
            {action.results.issue_key !== undefined && (
              <>
                {" · "}
                {t("setup.trial.issue", { type: action.results.issue_type ?? "" })}{" "}
                <Box component="code" dir="ltr">{action.results.issue_key}</Box>
              </>
            )}
          </Typography>
          {action.error !== "" && (
            <InlineAlert severity="error" title={t("setup.trial.failed")} testId="setup-trial-error">
              <span dir="auto">{action.error}</span>
            </InlineAlert>
          )}
          {steps.length > 0 && (
            <Box component="ul" sx={{ listStyle: "none", p: 0, m: 0, display: "flex", flexDirection: "column", gap: 1 }}>
              {steps.map((step) => (
                <Box component="li" key={step.key} data-testid={`setup-trial-step-${step.key}`} data-outcome={step.outcome}>
                  <Stack direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap" }}>
                    <StateBadge state={OUTCOME[step.outcome]} label={t(`setup.trial.outcome.${step.outcome}`)} variant="text" size="small" testId={`setup-trial-step-${step.key}-outcome`} />
                    <Box component="code" dir="ltr" sx={{ fontSize: "body2.fontSize" }}>{step.key}</Box>
                    <Typography variant="body2" dir="auto" sx={{ fontWeight: 600 }}>{step.status}</Typography>
                  </Stack>
                  {step.detail !== "" && <Typography variant="body2" dir="auto" sx={{ color: "text.secondary", paddingInlineStart: 3.5 }}>{step.detail}</Typography>}
                </Box>
              ))}
            </Box>
          )}
          {action.results.deleted !== undefined && (
            <StateBadge
              state={action.results.deleted ? "done" : "failed"}
              label={action.results.deleted ? t("setup.trial.deleted") : t("setup.trial.notDeleted")}
              variant="text"
              testId="setup-trial-deleted"
            />
          )}
          {steps.some((s) => s.outcome === "not_offered") && (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="setup-trial-not-offered">{t("setup.trial.notOfferedHelp")}</Typography>
          )}
        </Stack>
      )}
      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false);
          void start();
        }}
        title={t("setup.trial.confirmTitle", { key: projectKey })}
        message={t("setup.trial.confirm", { key: projectKey })}
        confirmLabel={t("setup.trial.confirmButton")}
        cancelLabel={t("register.cancel")}
        testId="setup-trial-confirm"
      />
    </Box>
  );
}
