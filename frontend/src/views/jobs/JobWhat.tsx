import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import type { Job } from "../../api/jobs";

/**
 * What a job runs, in a list's cell (JSW-63): its kind's title, a prompt job's word for it, or (a kind since removed)
 * the skill it ran, in its machine face. JSW-101: a job in an environment of its own says which, after it.
 */
export default function JobWhat({ job }: { job: Pick<Job, "type" | "kind" | "skill"> & { environment?: Pick<Job["environment"], "kind"> } }) {
  const { t } = useTranslation();
  const what = job.type === "prompt" ? <Box component="span" sx={{ color: "text.secondary" }}>{t("jobs.prompt")}</Box>
    : job.kind !== null ? <span dir="auto">{job.kind.title}</span>
    : <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{job.skill}</Box>;
  const where = job.environment?.kind;
  if (where === undefined || where === "main") return what;
  return <>{what} <Box component="span" sx={{ color: "text.secondary" }}>· {t(`jobs.environmentLabel.${where}`)}</Box></>;
}
