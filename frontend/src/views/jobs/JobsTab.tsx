import { useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { listJobs, startJob, type Job, type NewJob } from "../../api/jobs";
import { getTeams } from "../../api/teams";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { shortDate } from "../../lib/workspace/format";
import { useIsStaff } from "../auth/AuthProvider";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import { JOB_STATE, jobPath } from "./jobFormat";

type Column = "title" | "skill" | "state" | "drive" | "nodes" | "cost" | "created";

const EMPTY: NewJob = { skill: "", args: "", title: "", drive: "fresh", team: null };

/**
 * **A project's jobs** (JSW-62, the Jobs tab): every job, newest first, each linking to its page; **New job** starts
 * one the app drives (a fresh manager run per step, or one conversation resumed step by step) on a team. A terminal
 * job is started from its conversation (`jsw job start --drive terminal`) and listed here the same way. Live: any
 * `job.*` event of the project reads it again.
 */
export default function JobsTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const navigate = useNavigate();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => listJobs(slug), `jobs:${slug}:${version}`);
  const [kept, setKept] = useState<Job[] | null>(null);
  if (loaded.data !== undefined && kept !== loaded.data.jobs) setKept(loaded.data.jobs);
  useEventRefresh(ofFamilies(["job."], slug), () => setVersion((v) => v + 1), { active: false, fallbackMs: 60_000 });
  const [sort, setSort] = useState<DataTableSort<Column>>({ column: "created", direction: "desc" });
  const [draft, setDraft] = useState<NewJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const teams = useLoad(() => getTeams(), "teams");
  const rows = loaded.data?.jobs ?? kept ?? [];

  const columns: DataTableColumn<Job, Column>[] = [
    { id: "title", header: t("jobs.columns.title"), dir: "auto", render: (j) => <Link component={RouterLink} to={jobPath(slug, j.id)} data-testid={`jobs-${j.id}-link`}>{j.title}</Link> },
    { id: "skill", header: t("jobs.columns.skill"), dir: "ltr", render: (j) => <Box component="span" sx={{ fontFamily: "monospace" }}>{j.skill}</Box> },
    { id: "state", header: t("jobs.columns.state"), render: (j) => <StateBadge state={JOB_STATE[j.state]} label={t(`jobs.states.${j.state}`)} variant="text" testId={`jobs-${j.id}-state`} /> },
    { id: "drive", header: t("jobs.columns.drive"), render: (j) => t(`jobs.drives.${j.drive}`) },
    { id: "nodes", header: t("jobs.columns.nodes"), dir: "ltr", render: (j) => j.nodes || "—" },
    { id: "cost", header: t("jobs.columns.cost"), dir: "ltr", render: (j) => (j.cost_usd === null ? "—" : `$${j.cost_usd.toFixed(2)}`) },
    { id: "created", header: t("jobs.columns.created"), sortable: true, firstDirection: "desc", sortValue: (j) => j.created, dir: "ltr", render: (j) => shortDate(j.created, i18n.language) },
  ];

  const submit = async () => {
    if (draft === null) return;
    setBusy(true);
    setError(null);
    try {
      const job = await startJob(slug, { ...draft, skill: draft.skill.trim(), args: draft.args.trim(), title: draft.title.trim() });
      setDraft(null);
      void navigate(jobPath(slug, job.id));
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Stack sx={{ gap: 2 }}>
      <Stack direction="row" sx={{ gap: 2, alignItems: "flex-start" }}>
        <Typography variant="body2" sx={{ color: "text.secondary", flexGrow: 1 }}>{t("jobs.intro")}</Typography>
        <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} disabled={!staff} onClick={() => { setError(null); setDraft(EMPTY); }} data-testid="jobs-new">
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
      {draft !== null && (
        <FormDialog
          open
          onClose={() => setDraft(null)}
          onSubmit={() => void submit()}
          title={t("jobs.newTitle")}
          submitLabel={t("jobs.start")}
          cancelLabel={t("jobs.dialogCancel")}
          submitDisabled={draft.skill.trim() === ""}
          busy={busy}
          submitNote={error !== null ? <span dir="auto">{error}</span> : undefined}
          width="sm"
          testId="jobs-new-dialog"
        >
          <Stack sx={{ gap: 2 }}>
            <TextInputField label={t("jobs.fields.skill")} value={draft.skill} onChange={(skill) => setDraft({ ...draft, skill })} helperText={t("jobs.help.skill")} dir="ltr" testId="jobs-new-skill" />
            <TextInputField label={t("jobs.fields.args")} value={draft.args} onChange={(args) => setDraft({ ...draft, args })} helperText={t("jobs.help.args")} dir="ltr" testId="jobs-new-args" />
            <TextInputField label={t("jobs.fields.title")} value={draft.title} onChange={(title) => setDraft({ ...draft, title })} dir="auto" testId="jobs-new-title" />
            <SelectField
              label={t("jobs.fields.drive")}
              value={draft.drive}
              onChange={(drive) => setDraft({ ...draft, drive: drive as NewJob["drive"] })}
              options={(["fresh", "continue"] as const).map((d) => ({ value: d, label: t(`jobs.drives.${d}`) }))}
              helperText={t("jobs.help.drive")}
              testId="jobs-new-drive"
            />
            <SelectField
              label={t("jobs.fields.team")}
              value={draft.team === null ? "" : String(draft.team)}
              onChange={(team) => setDraft({ ...draft, team: team === "" ? null : Number(team) })}
              options={[{ value: "", label: t("jobs.teamDefault") }, ...(teams.data?.teams ?? []).map((team) => ({ value: String(team.id), label: team.name }))]}
              helperText={t("jobs.help.team")}
              optionDir="ltr"
              testId="jobs-new-team"
            />
          </Stack>
        </FormDialog>
      )}
    </Stack>
  );
}
