import { useState } from "react";
import { useTranslation } from "react-i18next";
import Stack from "@mui/material/Stack";

import { refusalText } from "../../api/client";
import { resumeJob, type Job } from "../../api/jobs";
import { StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { useIsStaff } from "../auth/AuthProvider";
import { ResumeNowButton } from "../projects/RunActivity";
import { JOB_STATE } from "./jobFormat";

/**
 * Where a job is, in a row (JSW-63, Active and the Jobs section): "Running 3 of 9 agents", "Paused, resumes at 20:10",
 * "Plan waits for you", "Stopped", as its state's badge. A paused job's row offers "Resume now" to staff (JSW-65): the
 * user's word that the usage window is open; the list reads again on the job's event.
 */
export default function JobProgress({ job, testId }: { job: Job; testId: string }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [busy, setBusy] = useState(false);
  const clock = (at: string) => new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(at));
  const label = job.paused !== null
    ? t("jobs.progress.paused", { at: clock(job.paused.resumes_at) })
    : job.state === "running" && job.agents.total > 0
      ? t("jobs.progress.agents", { live: job.agents.live, done: job.agents.done, total: job.agents.total })
      : t(`jobs.states.${job.state}`);
  const resume = async () => {
    setBusy(true);
    try {
      await resumeJob(job.id);
      snackbar.show({ message: t("jobs.resumedNow", { id: job.id }), severity: "success", testId: `${testId}-resumed` });
    } catch (cause) {
      snackbar.show({ message: refusalText(cause), severity: "error", testId: `${testId}-refused` });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
      <span title={job.state === "stopped" && job.stop_reason ? job.stop_reason : undefined}>
        <StateBadge state={job.paused !== null ? "waiting" : JOB_STATE[job.state]} label={label} variant="text" testId={testId} />
      </span>
      {job.paused !== null && staff && <ResumeNowButton disabled={busy} onClick={() => void resume()} testId={`${testId}-resume-now`} />}
    </Stack>
  );
}
