import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { listJobs, type Job } from "../../api/jobs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { shortDate } from "../../lib/workspace/format";
import { useIsStaff } from "../auth/AuthProvider";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import { JOB_STATE, jobPath } from "./jobFormat";
import JobWhat from "./JobWhat";
import NewJobDialog from "./NewJobDialog";

type Column = "title" | "what" | "state" | "drive" | "nodes" | "cost" | "created";

/**
 * **A project's jobs** (JSW-62, the Jobs tab): every job, newest first, each linking to its page; **New job** starts
 * one the app drives from a kind or a prompt (JSW-63, `NewJobDialog`); the Jobs section shows every project's. A terminal
 * job is started from its conversation (`jsw job start --drive terminal`) and listed here the same way. Live: any
 * `job.*` event of the project reads it again.
 */
export default function JobsTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => listJobs(slug), `jobs:${slug}:${version}`);
  const [kept, setKept] = useState<Job[] | null>(null);
  if (loaded.data !== undefined && kept !== loaded.data.jobs) setKept(loaded.data.jobs);
  useEventRefresh(ofFamilies(["job."], slug), () => setVersion((v) => v + 1), { active: false, fallbackMs: 60_000 });
  const [sort, setSort] = useState<DataTableSort<Column>>({ column: "created", direction: "desc" });
  const [creating, setCreating] = useState(false);
  const rows = loaded.data?.jobs ?? kept ?? [];

  const columns: DataTableColumn<Job, Column>[] = [
    { id: "title", header: t("jobs.columns.title"), dir: "auto", render: (j) => <Link component={RouterLink} to={jobPath(slug, j.id)} data-testid={`jobs-${j.id}-link`}>{j.title}</Link> },
    { id: "what", header: t("jobs.columns.what"), render: (j) => <JobWhat job={j} /> },
    { id: "state", header: t("jobs.columns.state"), render: (j) => <StateBadge state={JOB_STATE[j.state]} label={t(`jobs.states.${j.state}`)} variant="text" testId={`jobs-${j.id}-state`} /> },
    { id: "drive", header: t("jobs.columns.drive"), render: (j) => t(`jobs.drives.${j.drive}`) },
    { id: "nodes", header: t("jobs.columns.nodes"), dir: "ltr", render: (j) => j.nodes || "—" },
    { id: "cost", header: t("jobs.columns.cost"), dir: "ltr", render: (j) => (j.cost_usd === null ? "—" : `$${j.cost_usd.toFixed(2)}`) },
    { id: "created", header: t("jobs.columns.created"), sortable: true, firstDirection: "desc", sortValue: (j) => j.created, dir: "ltr", render: (j) => shortDate(j.created, i18n.language) },
  ];

  return (
    <Stack sx={{ gap: 2 }}>
      <Stack direction="row" sx={{ gap: 2, alignItems: "flex-start" }}>
        <Typography variant="body2" sx={{ color: "text.secondary", flexGrow: 1 }}>{t("jobs.intro")}</Typography>
        <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} disabled={!staff} onClick={() => setCreating(true)} data-testid="jobs-new">
          {t("jobs.new")}
        </Button>
      </Stack>
      <SignInHint text={t("jobs.signIn")} testId="jobs-sign-in-hint" />
      {loaded.error !== undefined && <InlineAlert severity="error" testId="jobs-error">{t("jobs.error")}</InlineAlert>}
      <DataTable<Job, Column>
        columns={columns}
        rows={rows}
        rowId={(j) => String(j.id)}
        sort={sort}
        onSort={(column, direction) => setSort({ column, direction })}
        hint={t("common.sortHint")}
        loading={loaded.loading && kept === null}
        loadingLabel={t("jobs.loading")}
        emptyLabel={t("jobs.empty")}
        density="dense"
        ariaLabel={t("project.tabs.jobs")}
        testId="jobs"
      />
      {creating && <NewJobDialog slug={slug} onClose={() => setCreating(false)} />}
    </Stack>
  );
}
