import { useTranslation } from "react-i18next";

import type { Job } from "../../api/jobs";
import { StateBadge } from "../../design-system/components/feedback";
import { JOB_STATE } from "./jobFormat";

/**
 * Where a job is, in a row (JSW-63, Active and the Jobs section): "Running 3 of 9 agents", "Paused, resumes at 20:10",
 * "Plan waits for you", "Stopped", as its state's badge.
 */
export default function JobProgress({ job, testId }: { job: Job; testId: string }) {
  const { t, i18n } = useTranslation();
  const clock = (at: string) => new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(at));
  const label = job.paused !== null
    ? t("jobs.progress.paused", { at: clock(job.paused.resumes_at) })
    : job.state === "running" && job.agents.total > 0
      ? t("jobs.progress.agents", { live: job.agents.live, done: job.agents.done, total: job.agents.total })
      : t(`jobs.states.${job.state}`);
  return (
    <span title={job.state === "stopped" && job.stop_reason ? job.stop_reason : undefined}>
      <StateBadge state={job.paused !== null ? "waiting" : JOB_STATE[job.state]} label={label} variant="text" testId={testId} />
    </span>
  );
}
