import { useState } from "react";
import { useTranslation } from "react-i18next";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { JobEnvironment as Environment, JobEnvironmentState } from "../../api/jobs";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { KeyValueList } from "../../design-system/components/lists";

/** An environment's state as a `StateBadge` state. */
const ENVIRONMENT_STATE: Record<JobEnvironmentState, StateBadgeState> = {
  main: "idle",
  making: "running",
  ready: "done",
  failed: "failed",
  released: "idle",
  wiped: "cancelled",
  gone: "cancelled",
};

/**
 * **A job's environment** on its page (JSW-101, D1): where it runs, chosen at its start. The main checkout says so in a
 * line (notes only: no writing tool is ever given to a run there). A dedicated one shows its state, its worktree's path
 * and branch, its instance's N, state and URLs, its latest operation and the extended boxes ticked; released when the
 * job ends (an instance stopped, the worktree kept), it is wiped from here, after a confirm (`can_wipe`).
 */
export default function JobEnvironment({ jobId, environment: env, staff, busy, onWipe }: {
  jobId: number; environment: Environment; staff: boolean; busy: boolean; onWipe: () => void;
}) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const urls = Object.entries(env.instance?.urls ?? {});
  const branch = env.branch ?? `job/${jobId}`;

  return (
    <Stack component="section" aria-labelledby="job-environment-heading" sx={{ gap: 1 }} data-testid="job-environment">
      <Typography id="job-environment-heading" variant="h6" component="h2">{t("jobs.environment.heading")}</Typography>
      {env.kind === "main" ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="job-environment-main">{t("jobs.environment.mainLine")}</Typography>
      ) : (
        <>
          {env.error !== "" && <InlineAlert severity="error" testId="job-environment-error"><span dir="auto">{env.error}</span></InlineAlert>}
          <KeyValueList
            testId="job-environment-facts"
            rows={[
              { id: "kind", label: t("jobs.environment.fields.kind"), value: t(`jobs.environments.${env.kind}`) },
              { id: "state", label: t("jobs.environment.fields.state"), value: (
                <StateBadge state={ENVIRONMENT_STATE[env.state]} label={t(`jobs.environment.states.${env.state}`)} variant="text" testId="job-environment-state" />
              ) },
              { id: "path", label: t("jobs.environment.fields.path"), value: env.path ?? "—", dir: "ltr" as const },
              { id: "branch", label: t("jobs.environment.fields.branch"), value: env.branch ?? "—", dir: "ltr" as const },
              ...(env.kind === "instance" ? [
                { id: "instance", label: t("jobs.environment.fields.instance"), value: env.instance === null ? t("jobs.environment.noInstance") : t("jobs.environment.instanceLine", {
                  n: env.instance.n ?? "—", state: t(`instances.state.${env.instance.state}`, { defaultValue: env.instance.state }),
                }) },
                { id: "urls", label: t("jobs.environment.fields.urls"), dir: "ltr" as const, value: urls.length === 0 ? t("jobs.environment.noUrls") : (
                  <Stack component="span" sx={{ gap: 0.5 }}>
                    {urls.map(([label, url]) => <span key={label}>{label}: <a href={url} target="_blank" rel="noreferrer">{url}</a></span>)}
                  </Stack>
                ) },
              ] : []),
              ...(env.op !== null ? [{ id: "op", label: t("jobs.environment.fields.op"), value: (
                <>
                  {t("jobs.environment.opLine", { action: t(`jobs.environment.ops.${env.op.action}`), status: t(`jobs.environment.opStatus.${env.op.status}`) })}
                  {env.op.error !== "" && <> · <span dir="auto">{env.op.error}</span></>}
                </>
              ) }] : []),
              { id: "tools", label: t("jobs.environment.fields.tools"), value: env.tools.length === 0 ? t("jobs.environment.noTools")
                : env.tools.map((tool) => t(`jobs.permissions.tools.${tool}`, { defaultValue: tool })).join(", ") },
            ]}
          />
          <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("jobs.environment.released")}</Typography>
          {staff && (
            <Stack direction="row">
              <Button color="error" variant="outlined" size="small" disabled={busy || !env.can_wipe} onClick={() => setConfirming(true)} data-testid="job-environment-wipe">
                {t("jobs.environment.wipe")}
              </Button>
            </Stack>
          )}
          <ConfirmDialog
            open={confirming}
            onClose={() => setConfirming(false)}
            onConfirm={() => { setConfirming(false); onWipe(); }}
            title={t("jobs.environment.wipeTitle", { id: jobId })}
            message={t(env.kind === "instance" ? "jobs.environment.wipeConfirmInstance" : "jobs.environment.wipeConfirm", { branch })}
            confirmLabel={t("jobs.environment.wipe")}
            cancelLabel={t("jobs.dialogCancel")}
            tone="destructive"
            testId="job-environment-wipe-confirm"
          />
        </>
      )}
    </Stack>
  );
}
