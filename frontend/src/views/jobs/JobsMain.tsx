import { useState } from "react";
import { Link as RouterLink, Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { listJobsIn, type ProjectJob } from "../../api/jobs";
import { InlineAlert } from "../../design-system/components/feedback";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { PanelTabs } from "../../design-system/components/tabs";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { shortDate } from "../../lib/workspace/format";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import { JOB_GROUP, JOB_GROUPS, jobPath, type JobGroup } from "./jobFormat";
import JobProgress from "./JobProgress";
import JobWhat from "./JobWhat";
import KindsTab from "./KindsTab";
import NewJobDialog from "./NewJobDialog";

const TABS = ["list", "kinds"] as const;
type Tab = (typeof TABS)[number];
const isTab = (tab: string | undefined): tab is Tab => TABS.includes(tab as Tab);

/**
 * **Jobs** (JSW-63, `/jobs/:tab`): the sidebar's Jobs section, two tabs. **Jobs**: every project's jobs, grouped by
 * state (active, waiting on you, done, failed), each opening its page; New job picks the project, then a kind or a
 * prompt. **Kinds**: the job kinds, each a skill added on purpose and its card (`KindsTab`). A project's own Jobs tab
 * is that project's view of the same list.
 */
export default function JobsMain() {
  const { t } = useTranslation();
  const { tab } = useParams();
  const current = isTab(tab) ? tab : undefined;
  usePageTitle(current === undefined ? undefined : t(`jobs.section.tabs.${current}`));
  if (current === undefined) return <Navigate to={`/jobs/${TABS[0]}`} replace />;
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <ScreenHeader title={t("pages.jobs")} subtitle={t("jobs.section.intro")} />
      <PanelTabs
        tabs={TABS.map((id) => ({ id, label: t(`jobs.section.tabs.${id}`), link: { component: RouterLink, to: `/jobs/${id}` } }))}
        value={current}
        fullWidth={false}
        ariaLabel={t("jobs.section.tabsLabel")}
        testId="jobs-section-tabs"
      />
      {current === "list" ? <EveryJob /> : <KindsTab />}
    </Box>
  );
}

type Column = "title" | "project" | "what" | "state" | "cost" | "created";

/** Every project's jobs, by group; live on any job's event. */
function EveryJob() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => listJobsIn([]), `jobs-all:${version}`);
  const [kept, setKept] = useState<ProjectJob[] | null>(null);
  if (loaded.data !== undefined && kept !== loaded.data.jobs) setKept(loaded.data.jobs);
  useEventRefresh(ofFamilies(["job."]), () => setVersion((v) => v + 1), { active: false, fallbackMs: 60_000 });
  const [creating, setCreating] = useState(false);
  const rows = loaded.data?.jobs ?? kept;

  return (
    <Stack sx={{ gap: 3 }}>
      <Stack direction="row" sx={{ gap: 2, alignItems: "flex-start" }}>
        <Typography variant="body2" sx={{ color: "text.secondary", flexGrow: 1 }}>{t("jobs.intro")}</Typography>
        <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} disabled={!staff} onClick={() => setCreating(true)} data-testid="jobs-all-new">
          {t("jobs.new")}
        </Button>
      </Stack>
      <SignInHint text={t("jobs.signIn")} testId="jobs-all-sign-in-hint" />
      {rows === null && loaded.error !== undefined && <InlineAlert severity="error" testId="jobs-all-error">{t("jobs.error")}</InlineAlert>}
      {rows === null && loaded.error === undefined && <LoadingLine testId="jobs-all-loading">{t("jobs.loading")}</LoadingLine>}
      {rows !== null && rows.length === 0 && <EmptyState testId="jobs-all-empty">{t("jobs.empty")}</EmptyState>}
      {rows !== null && JOB_GROUPS.map((group) => {
        const mine = rows.filter((j) => JOB_GROUP[j.state] === group);
        return mine.length === 0 ? null : <Group key={group} group={group} rows={mine} />;
      })}
      {creating && <NewJobDialog onClose={() => setCreating(false)} />}
    </Stack>
  );
}

function Group({ group, rows }: { group: JobGroup; rows: ProjectJob[] }) {
  const { t, i18n } = useTranslation();
  const testId = `jobs-all-${group}`;
  const columns: DataTableColumn<ProjectJob, Column>[] = [
    { id: "title", header: t("jobs.columns.title"), dir: "auto", render: (j) => <Link component={RouterLink} to={jobPath(j.project, j.id)} data-testid={`${testId}-${j.id}-link`}>{j.title}</Link> },
    { id: "project", header: t("jobs.columns.project"), dir: "auto", render: (j) => j.project_name },
    { id: "what", header: t("jobs.columns.what"), render: (j) => <JobWhat job={j} /> },
    { id: "state", header: t("jobs.columns.state"), render: (j) => <JobProgress job={j} testId={`${testId}-${j.id}-state`} /> },
    { id: "cost", header: t("jobs.columns.cost"), dir: "ltr", render: (j) => (j.cost_usd === null ? "—" : `$${j.cost_usd.toFixed(2)}`) },
    { id: "created", header: t("jobs.columns.created"), dir: "ltr", render: (j) => shortDate(j.created, i18n.language) },
  ];
  return (
    <Stack component="section" aria-labelledby={`${testId}-title`} sx={{ gap: 1 }} data-testid={testId}>
      <Typography variant="h6" component="h2" id={`${testId}-title`}>{t(`jobs.section.groups.${group}`, { count: rows.length })}</Typography>
      <DataTable<ProjectJob, Column>
        columns={columns}
        rows={rows}
        rowId={(j) => String(j.id)}
        emptyLabel={t("jobs.empty")}
        density="dense"
        stickyHeader={false}
        ariaLabel={t(`jobs.section.groups.${group}`, { count: rows.length })}
        testId={`${testId}-table`}
      />
    </Stack>
  );
}
