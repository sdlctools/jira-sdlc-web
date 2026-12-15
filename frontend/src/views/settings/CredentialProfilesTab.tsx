import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import {
  CREDENTIAL_KEYS, OWNERS_KEY, createCredentialProfile, getCredentialProfiles, updateCredentialProfile,
  type CredentialKey, type CredentialProfile, type ProfileValues,
} from "../../api/credentialProfiles";
import { fieldErrors, type FieldErrors } from "../../api/setup";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import { useLoad } from "../shared/useLoad";

type Column = "name" | "owners" | "keys" | "projects" | "actions";
type Field = CredentialKey | typeof OWNERS_KEY;
const FIELDS: Field[] = [OWNERS_KEY, ...CREDENTIAL_KEYS];
const isSecret = (key: Field) => key.endsWith("_TOKEN");

/**
 * **Settings → Credential profiles** (`/settings/credentials`, JSW-37): the machine's profiles, one file of
 * credentials per organization (`~/.config/jira-sdlc/profiles/<name>.env`) that projects name instead of carrying their
 * own tokens. Staff only: the list names each profile, its GitHub owners, whether each key is set (never a value) and
 * the projects using it. Staff create one (all seven keys and the owners) and replace one key at a time; after a
 * change every project using the profile has its checks run again, so one edit reaches them all.
 */
export default function CredentialProfilesTab() {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [version, setVersion] = useState(0);
  const loaded = useLoad(() => getCredentialProfiles(), `credential-profiles:${version}:${staff}`);
  // The dialog: a new profile, or one key of an existing one.
  const [editing, setEditing] = useState<{ name: string; existing: boolean; key: Field; values: ProfileValues } | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const readOnly = loaded.data?.read_only ?? "";

  const open = (profile: CredentialProfile | null) => {
    setErrors({});
    setError(null);
    setEditing(profile === null ? { name: "", existing: false, key: OWNERS_KEY, values: {} } : { name: profile.name, existing: true, key: "GITHUB_PAT_TOKEN", values: {} });
  };

  const save = async () => {
    if (editing === null) return;
    setBusy(true);
    setError(null);
    setErrors({});
    try {
      const done = editing.existing
        ? await updateCredentialProfile(editing.name, { [editing.key]: editing.values[editing.key] ?? "" })
        : await createCredentialProfile(editing.name, editing.values);
      setEditing(null);
      setVersion((v) => v + 1);
      snackbar.show({
        message: t("settings.credentials.saved", { name: done.name, n: done.checks_queued?.length ?? 0 }),
        severity: "success",
        testId: "credential-profiles-saved",
      });
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const columns: DataTableColumn<CredentialProfile, Column>[] = [
    {
      id: "name", header: t("settings.credentials.columns.name"), dir: "ltr",
      render: (p) => (
        <Stack sx={{ gap: 0.25 }}>
          <Box component="span" sx={{ fontWeight: 600 }}>{p.name}{p.default ? ` · ${t("settings.credentials.default")}` : ""}</Box>
          <Box component="span" sx={{ fontFamily: "monospace", fontSize: "caption.fontSize", color: "text.secondary", overflowWrap: "anywhere" }}>{p.path} · {p.mode}</Box>
        </Stack>
      ),
    },
    { id: "owners", header: t("settings.credentials.columns.owners"), dir: "ltr", render: (p) => p.owners.join(" ") || "—" },
    {
      id: "keys", header: t("settings.credentials.columns.keys"),
      render: (p) => {
        const set = p.keys.filter((k) => k.state === "set").length;
        const ok = p.complete && p.private;
        return (
          <StateBadge
            state={ok ? "done" : "failed"}
            label={!p.private ? t("settings.credentials.open", { mode: p.mode }) : t("settings.credentials.keysSet", { n: set, of: p.keys.length })}
            size="small"
            testId={`credential-profile-${p.name}-keys`}
          />
        );
      },
    },
    {
      id: "projects", header: t("settings.credentials.columns.projects"), dir: "ltr",
      render: (p) => p.projects.map((u) => u.slug).join(", ") || "—",
    },
    ...(staff && readOnly === "" ? [{
      id: "actions" as const, header: t("settings.credentials.columns.actions"),
      render: (p: CredentialProfile) => (
        <Button size="small" onClick={() => open(p)} aria-label={t("settings.credentials.replaceOne", { name: p.name })} data-testid={`credential-profile-${p.name}-replace`}>
          {t("settings.credentials.replace")}
        </Button>
      ),
    }] : []),
  ];

  const setValue = (key: Field) => (value: string) =>
    setEditing((e) => (e === null ? e : { ...e, values: { ...e.values, [key]: value } }));
  // A plain field, as the Setup tab's secrets: a token is a password input, never offered to a password manager.
  const input = (key: Field) => (
    <TextField
      key={key}
      label={key}
      value={editing?.values[key] ?? ""}
      onChange={(e) => setValue(key)(e.target.value)}
      type={isSecret(key) ? "password" : "text"}
      error={errors[key] !== undefined}
      helperText={errors[key] ?? t(`settings.credentials.help.${key}`)}
      size="small"
      fullWidth
      slotProps={{
        inputLabel: { shrink: true },
        htmlInput: { dir: "ltr", autoComplete: isSecret(key) ? "new-password" : "off", spellCheck: false, "data-testid": `credential-profile-form-${key}` },
      }}
    />
  );
  const complete = editing !== null && (editing.existing
    ? (editing.values[editing.key] ?? "").trim() !== ""
    : editing.name.trim() !== "" && FIELDS.every((k) => (editing.values[k] ?? "").trim() !== ""));

  return (
    <Paper variant="outlined" data-testid="credential-profiles-tab" sx={{ p: 3 }}>
      <Stack spacing={2}>
        <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
          <Typography variant="body2" sx={{ color: "text.secondary", flex: 1, minWidth: 240 }}>
            {t("settings.credentials.intro")}{" "}
            {loaded.data !== undefined && <Box component="code" dir="ltr">{loaded.data.folder}</Box>}
          </Typography>
          {staff && readOnly === "" && (
            <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => open(null)} data-testid="credential-profiles-new">
              {t("settings.credentials.new")}
            </Button>
          )}
        </Stack>
        {!staff && <InlineAlert severity="info" testId="credential-profiles-staff-only">{t("settings.credentials.staffOnly")}</InlineAlert>}
        {readOnly !== "" && <InlineAlert severity="info" testId="credential-profiles-instance"><span dir="auto">{readOnly}</span></InlineAlert>}
        {staff && loaded.error !== undefined && <InlineAlert severity="error" testId="credential-profiles-error">{t("settings.credentials.error")}</InlineAlert>}
        {staff && (
          <DataTable<CredentialProfile, Column>
            columns={columns}
            rows={loaded.data?.profiles ?? []}
            rowId={(p) => p.name}
            loading={loaded.loading}
            loadingLabel={t("settings.credentials.loading")}
            emptyLabel={t("settings.credentials.empty")}
            density="dense"
            ariaLabel={t("nav.settingsCredentials")}
            testId="credential-profiles-table"
          />
        )}
      </Stack>
      <FormDialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        onSubmit={() => void save()}
        title={editing?.existing ? t("settings.credentials.replaceTitle", { name: editing.name }) : t("settings.credentials.newTitle")}
        submitLabel={t("settings.credentials.save")}
        cancelLabel={t("register.cancel")}
        submitDisabled={!complete}
        busy={busy}
        testId="credential-profile-form"
      >
        <Stack sx={{ gap: 2 }}>
          <Typography variant="body2">{editing?.existing ? t("settings.credentials.replaceIntro") : t("settings.credentials.newIntro")}</Typography>
          {error !== null && (
            <InlineAlert severity="error" title={t("settings.credentials.refused")} testId="credential-profile-form-refused"><span dir="auto">{error}</span></InlineAlert>
          )}
          {editing !== null && !editing.existing && (
            <TextInputField
              label={t("settings.credentials.fields.name")}
              value={editing.name}
              onChange={(name) => setEditing((e) => (e === null ? e : { ...e, name }))}
              error={errors.name !== undefined}
              helperText={errors.name ?? t("settings.credentials.help.name")}
              dir="ltr"
              testId="credential-profile-form-name"
            />
          )}
          {editing !== null && editing.existing && (
            <>
              <SelectField
                label={t("settings.credentials.fields.key")}
                value={editing.key}
                onChange={(key) => setEditing((e) => (e === null ? e : { ...e, key: key as Field, values: {} }))}
                options={FIELDS.map((k) => ({ value: k, label: k }))}
                optionDir="ltr"
                fullWidth
                testId="credential-profile-form-key"
              />
              {input(editing.key)}
            </>
          )}
          {editing !== null && !editing.existing && FIELDS.map(input)}
        </Stack>
      </FormDialog>
    </Paper>
  );
}
