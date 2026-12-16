import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { BaseBranchStep, SetupAction } from "../../api/setup";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { useSetupAction } from "./useSetupAction";

type Props = {
  slug: string;
  base: string;
  production: string;
  hasLocal: boolean;
  onOrigin: boolean;
  initial: SetupAction | null;
  staff: boolean;
  /** The branch is there now: the form adds it to what it knows. */
  onCreated: (base: string) => void;
};

/**
 * **The base branch** (jst-install 2b): the skills branch every issue from the base branch the project's
 * `stack.d/STACK.md` records (JSW-148; `base` and `production` are that document's, never the team file's), so it
 * must exist here and on origin. Shown while it is missing from either. Creating it from the production branch
 * pushes a branch other people see, so it asks first; the main checkout stays on its branch.
 */
export default function BaseBranchPanel({ slug, base, production, hasLocal, onOrigin, initial, staff, onCreated }: Props) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  // Only a run watched from this page says "created"; an old one is history once the branch exists.
  const [created, setCreated] = useState(false);
  const { action, live, error, busy, start } = useSetupAction(slug, "base_branch", initial, (done) => {
    if (done.status !== "done") return;
    setCreated(true);
    onCreated(done.params.base ?? base);
  });
  const finished = action !== null && !live;
  if (hasLocal && onOrigin && !created) return null;

  const where = !hasLocal && !onOrigin ? "neither" : hasLocal ? "local" : "origin";
  return (
    <InlineAlert
      severity={created ? "success" : "warning"}
      title={created ? t("setup.branch.created", { base }) : t("setup.branch.missing", { base })}
      testId="setup-branch"
    >
      <Stack sx={{ gap: 1 }}>
        {!created && <span>{t(`setup.branch.where.${where}`, { base, production })}</span>}
        {action !== null && (
          <Stack sx={{ gap: 0.5 }} data-testid="setup-branch-steps">
            {live && <StateBadge state="running" label={t(`setup.actions.status.${action.status}`)} size="small" testId="setup-branch-status" />}
            {(action.results.steps as BaseBranchStep[] | undefined)?.map((step) => (
              <Typography key={step.id} variant="body2" component="div">
                <StateBadge state={step.outcome === "done" ? "done" : "failed"} label={t(`setup.branch.steps.${step.id}`)} variant="text" size="small" testId={`setup-branch-step-${step.id}`} />
                {step.detail !== "" && <Box component="span" dir="auto" sx={{ color: "text.secondary", paddingInlineStart: 3.5, display: "block" }}>{step.detail}</Box>}
              </Typography>
            ))}
            {finished && action.error !== "" && <Box component="span" dir="auto" sx={{ color: "error.main" }} data-testid="setup-branch-error">{action.error}</Box>}
          </Stack>
        )}
        {error !== null && <Box component="span" dir="auto" sx={{ color: "error.main" }} data-testid="setup-branch-refused">{error}</Box>}
        {staff && !created && (
          <Box>
            <Button variant="outlined" size="small" onClick={() => setConfirming(true)} disabled={busy || live} data-testid="setup-branch-create">
              {t(`setup.branch.button.${where}`, { base, production })}
            </Button>
          </Box>
        )}
      </Stack>
      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false);
          void start();
        }}
        title={t("setup.branch.confirmTitle", { base })}
        message={t(`setup.branch.confirm.${where}`, { base, production })}
        confirmLabel={t("setup.branch.confirmButton")}
        cancelLabel={t("register.cancel")}
        testId="setup-branch-confirm"
      />
    </InlineAlert>
  );
}
