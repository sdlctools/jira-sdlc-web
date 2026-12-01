import { useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import { createEpic, listEpics, type EpicRow } from "../../api/epics";
import { IssueStatusChip } from "../../blocks/status";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { ActionBar } from "../../design-system/components/toolbars";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

type EpicColumn = "key" | "summary" | "status" | "done" | "left" | "issues" | "links";

/**
 * **A project's epics** (JSW-76, `/projects/<slug>/epics`): every Jira Epic of the project, each with its done and left
 * (its issues, ideas and their open questions, items, requests and jobs), a row opening the epic's page. Staff make a
 * new one: in Jira, by the app as the assigner. Live: the project's `epic.*` and `project.jira_synced` events.
 */
export default function EpicsTab({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const navigate = useNavigate();
  const [version, setVersion] = useState(0);
  const [adding, setAdding] = useState(false);
  const loaded = useLoad(() => listEpics(slug), `epics:${slug}:${version}`);
  useEventRefresh(ofFamilies(["epic.", "idea.", "backlog_", "job."], slug), () => setVersion((v) => v + 1));

  const columns: DataTableColumn<EpicRow, EpicColumn>[] = [
    { id: "key", header: t("epics.columns.key"), dir: "ltr", render: (e) => <Link component={RouterLink} to={`/epics/${e.key}`} data-testid={`epics-row-${e.key}-link`}>{e.key}</Link> },
    { id: "summary", header: t("epics.columns.summary"), dir: "auto", render: (e) => <Box component="span" sx={{ overflowWrap: "anywhere" }}>{e.summary}</Box> },
    { id: "status", header: t("epics.columns.status"), render: (e) => <IssueStatusChip status={e.status} testId={`epics-row-${e.key}-status`} /> },
    { id: "done", header: t("epics.columns.done"), render: (e) => <span data-testid={`epics-row-${e.key}-done`}>{e.total.done}</span> },
    { id: "left", header: t("epics.columns.left"), render: (e) => <span data-testid={`epics-row-${e.key}-left`}>{e.total.left}</span> },
    { id: "issues", header: t("epics.columns.issues"), render: (e) => e.issues },
    { id: "links", header: t("epics.columns.links"), render: (e) => e.links },
  ];

  return (
    <Stack sx={{ gap: 2, minWidth: 0 }}>
      <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("epics.intro")}</Typography>
      {loaded.error !== undefined && <InlineAlert severity="error" testId="epics-error">{t("epics.error")}</InlineAlert>}
      <DataTable<EpicRow, EpicColumn>
        columns={columns}
        rows={loaded.data?.epics ?? []}
        rowId={(e) => e.key}
        onRowClick={(e) => void navigate(`/epics/${e.key}`)}
        loading={loaded.loading && loaded.data === undefined}
        loadingLabel={t("epics.loading")}
        emptyLabel={t("epics.empty")}
        density="dense"
        toolbar={
          <Stack sx={{ gap: 1 }}>
            <ActionBar testId="epics-actions" ariaLabel={t("epics.actionsLabel")}>
              <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setAdding(true)} disabled={!staff} data-testid="epics-add">
                {t("epics.add")}
              </Button>
            </ActionBar>
            <SignInHint text={t("epics.signIn")} testId="epics-sign-in-hint" />
          </Stack>
        }
        ariaLabel={t("epics.listLabel")}
        testId="epics-list"
      />
      {adding && <NewEpicDialog slug={slug} onMade={(key) => void navigate(`/epics/${key}`)} onClose={() => setAdding(false)} />}
    </Stack>
  );
}

/** A new Epic: its summary and description, made in Jira by the app (as the assigner), then its page. */
function NewEpicDialog({ slug, onMade, onClose }: { slug: string; onMade: (key: string) => void; onClose: () => void }) {
  const { t } = useTranslation();
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = () => {
    setBusy(true);
    setError(null);
    createEpic(slug, summary.trim(), description).then((made) => onMade(made.key), (cause: unknown) => setError(refusalText(cause)))
      .finally(() => setBusy(false));
  };
  return (
    <FormDialog
      open
      onClose={onClose}
      onSubmit={submit}
      title={t("epics.form.title")}
      submitLabel={t("epics.form.add")}
      cancelLabel={t("register.cancel")}
      submitDisabled={summary.trim() === "" || busy}
      busy={busy}
      width="sm"
      testId="epics-add-dialog"
    >
      <Stack sx={{ gap: 2, pt: 1 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("epics.form.help")}</Typography>
        {error !== null && (
          <InlineAlert severity="error" title={t("epics.refused")} testId="epics-add-dialog-error"><span dir="auto">{error}</span></InlineAlert>
        )}
        <TextInputField label={t("epics.form.summary")} value={summary} onChange={setSummary} dir="auto" testId="epics-add-dialog-summary" />
        <TextInputField label={t("epics.form.description")} value={description} onChange={setDescription} multiline rows={5} dir="auto" testId="epics-add-dialog-description" />
      </Stack>
    </FormDialog>
  );
}
