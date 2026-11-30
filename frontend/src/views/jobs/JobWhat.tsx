import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import type { Job } from "../../api/jobs";

/**
 * What a job runs, in a list's cell (JSW-63): its kind's title, a prompt job's word for it, or (a kind since removed)
 * the skill it ran, in its machine face.
 */
export default function JobWhat({ job }: { job: Pick<Job, "type" | "kind" | "skill"> }) {
  const { t } = useTranslation();
  if (job.type === "prompt") return <Box component="span" sx={{ color: "text.secondary" }}>{t("jobs.prompt")}</Box>;
  if (job.kind !== null) return <span dir="auto">{job.kind.title}</span>;
  return <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{job.skill}</Box>;
}
