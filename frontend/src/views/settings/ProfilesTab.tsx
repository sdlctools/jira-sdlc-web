import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import { createProfile, EFFORTS, getProfiles, updateProfile, type WorkerProfile, type WorkerProfileFields } from "../../api/profiles";
import { fieldErrors, type FieldErrors } from "../../api/setup";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import { useLoad } from "../shared/useLoad";

type Column = "name" | "model" | "effort" | "note" | "state" | "actions";

const EMPTY: WorkerProfileFields = { name: "", model: "", effort: "", note: "" };

/**
 * **Settings → Worker profiles** (`/settings/profiles`, JSW-20): the workspace's profiles, a name for a model and an
 * effort that runs are given instead of a model name. Every project picks its defaults per role from these (its Setup
 * tab), and staff may pick another for one run. Staff create, edit and retire them; a retired one stays for the runs
 * that ran with it and can't be picked for a new one, and an edit never changes what a past run ran with.
 */
export default function ProfilesTab() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getProfiles(), `profiles:${version}`);
  // The dialog: a new profile (null id) or an edit of one.
  const [editing, setEditing] = useState<{ id: number | null; fields: WorkerProfileFields } | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const open = (profile: WorkerProfile | null) => {
    setErrors({});
    setError(null);
    setEditing(profile === null ? { id: null, fields: EMPTY }
      : { id: profile.id, fields: { name: profile.name, model: profile.model, effort: profile.effort, note: profile.note } });
  };

  const save = async () => {
    if (editing === null) return;
    setBusy(true);
    setError(null);
    setErrors({});
    try {
      const done = editing.id === null ? await createProfile(editing.fields) : await updateProfile(editing.id, editing.fields);
      setEditing(null);
      setVersion((v) => v + 1);
      snackbar.show({ message: t("settings.profiles.saved", { name: done.name }), severity: "success", testId: "profiles-saved" });
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const retire = async (profile: WorkerProfile, retired: boolean) => {
    setError(null);
    try {
      await updateProfile(profile.id, { retired });
      setVersion((v) => v + 1);
      snackbar.show({ message: t(retired ? "settings.profiles.retiredDone" : "settings.profiles.restoredDone", { name: profile.name }), severity: "success", testId: "profiles-retired" });
    } catch (cause) {
      setError(refusalText(cause));
    }
  };

  const columns: DataTableColumn<WorkerProfile, Column>[] = [
    { id: "name", header: t("settings.profiles.columns.name"), dir: "ltr", render: (p) => <Box component="span" sx={{ fontWeight: 600 }}>{p.name}</Box> },
    { id: "model", header: t("settings.profiles.columns.model"), dir: "ltr", render: (p) => <Box component="span" sx={{ fontFamily: "monospace" }}>{p.model}</Box> },
    { id: "effort", header: t("settings.profiles.columns.effort"), render: (p) => (p.effort === "" ? t("settings.profiles.effortDefault") : <span dir="ltr">{p.effort}</span>) },
    { id: "note", header: t("settings.profiles.columns.note"), dir: "auto", render: (p) => p.note || "—" },
    {
      id: "state", header: t("settings.profiles.columns.state"),
      render: (p) => <StateBadge state={p.retired ? "cancelled" : "done"} label={t(p.retired ? "settings.profiles.retired" : "settings.profiles.active")} size="small" testId={`profile-${p.name}-state`} />,
    },
    ...(staff ? [{
      id: "actions" as const, header: t("settings.profiles.columns.actions"),
      render: (p: WorkerProfile) => (
        <Stack direction="row" sx={{ gap: 1 }}>
          <Button size="small" onClick={() => open(p)} aria-label={t("settings.profiles.editOne", { name: p.name })} data-testid={`profile-${p.name}-edit`}>
            {t("settings.profiles.edit")}
          </Button>
          <Button size="small" onClick={() => void retire(p, !p.retired)} aria-label={t(p.retired ? "settings.profiles.restoreOne" : "settings.profiles.retireOne", { name: p.name })} data-testid={`profile-${p.name}-retire`}>
            {t(p.retired ? "settings.profiles.restore" : "settings.profiles.retire")}
          </Button>
        </Stack>
      ),
    }] : []),
  ];

  const set = (key: keyof WorkerProfileFields) => (value: string) =>
    setEditing((e) => (e === null ? e : { ...e, fields: { ...e.fields, [key]: value } }));
  const field = (key: "name" | "model" | "note") => ({
    label: t(`settings.profiles.fields.${key}`),
    value: editing?.fields[key] ?? "",
    onChange: set(key),
    error: errors[key] !== undefined,
    helperText: errors[key] ?? t(`settings.profiles.help.${key}`),
    testId: `profile-form-${key}`,
  });

  return (
    <Paper variant="outlined" data-testid="profiles-tab" sx={{ p: 3 }}>
      <Stack spacing={2}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          <Typography variant="body2" sx={{ color: "text.secondary", flex: 1, minWidth: 240 }}>{t("settings.profiles.intro")}</Typography>
          {staff && (
            <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => open(null)} data-testid="profiles-new">
              {t("settings.profiles.new")}
            </Button>
          )}
        </Stack>
        {!staff && <InlineAlert severity="info" testId="profiles-read-only">{t("settings.profiles.readOnly")}</InlineAlert>}
        {loaded.error !== undefined && <InlineAlert severity="error" testId="profiles-error">{t("settings.profiles.error")}</InlineAlert>}
        {error !== null && editing === null && (
          <InlineAlert severity="error" title={t("settings.profiles.refused")} testId="profiles-refused"><span dir="auto">{error}</span></InlineAlert>
        )}
        <DataTable<WorkerProfile, Column>
          columns={columns}
          rows={loaded.data?.profiles ?? []}
          rowId={(p) => String(p.id)}
          loading={loaded.loading}
          loadingLabel={t("settings.profiles.loading")}
          emptyLabel={t("settings.profiles.empty")}
          density="dense"
          ariaLabel={t("nav.settingsProfiles")}
          testId="profiles-table"
        />
      </Stack>
      <FormDialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        onSubmit={() => void save()}
        title={editing?.id === null ? t("settings.profiles.newTitle") : t("settings.profiles.editTitle", { name: editing?.fields.name ?? "" })}
        submitLabel={t("settings.profiles.save")}
        cancelLabel={t("register.cancel")}
        submitDisabled={editing === null || editing.fields.name.trim() === "" || editing.fields.model.trim() === ""}
        busy={busy}
        testId="profile-form"
      >
        <Stack sx={{ gap: 2 }}>
          {editing?.id !== null && <Typography variant="body2">{t("settings.profiles.editIntro")}</Typography>}
          {error !== null && editing !== null && (
            <InlineAlert severity="error" title={t("settings.profiles.refused")} testId="profile-form-refused"><span dir="auto">{error}</span></InlineAlert>
          )}
          <TextInputField {...field("name")} dir="ltr" />
          <TextInputField {...field("model")} dir="ltr" monospace />
          <SelectField
            label={t("settings.profiles.fields.effort")}
            value={editing?.fields.effort ?? ""}
            onChange={set("effort")}
            emptyOption={t("settings.profiles.effortDefault")}
            options={EFFORTS.map((e) => ({ value: e, label: e }))}
            helperText={errors.effort ?? t("settings.profiles.help.effort")}
            optionDir="ltr"
            fullWidth
            testId="profile-form-effort"
          />
          <TextInputField {...field("note")} dir="auto" />
        </Stack>
      </FormDialog>
    </Paper>
  );
}
