import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { getProfiles, type WorkerProfile } from "../../api/profiles";
import { getQaSetting, setQaSetting } from "../../api/qa";
import type { QaSetting } from "../../api/types";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, SettingsSection, SwitchField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { profileLabel } from "../projects/profileLabel";
import SignInHint from "../shared/SignInHint";
import { useLoad } from "../shared/useLoad";

/**
 * **Settings → QA** (`/settings/qa`, JSW-51): whether this station runs QA, that is has Chrome with Claude in Chrome
 * signed in (off by default: a QA run is refused here, and an executor's end says "QA: no browser on <station>"), and
 * the profile its QA runs get when the project sets none for the `qa` role (none: the default model, Sonnet). One QA
 * run at a time per station. Staff change it; anyone reads it.
 */
export default function QaTab() {
  const { t } = useTranslation();
  const loaded = useLoad(() => Promise.all([getQaSetting(), getProfiles()]), "qa-setting");
  if (loaded.loading) return <LoadingLine testId="qa-setting-loading">{t("settings.qa.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId="qa-setting-error">{t("settings.qa.error")}</InlineAlert>;
  const [setting, { profiles }] = loaded.data;
  return <QaForm initial={setting} profiles={profiles} />;
}

function QaForm({ initial, profiles }: { initial: QaSetting; profiles: WorkerProfile[] }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const [saved, setSaved] = useState(initial);
  const [enabled, setEnabled] = useState(initial.enabled);
  const [profile, setProfile] = useState(initial.profile === null ? "" : String(initial.profile.id));
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const before = saved.profile === null ? "" : String(saved.profile.id);
  const dirty = enabled !== saved.enabled || profile !== before;
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  // A retired profile stays shown while it is the one set: its runs get the default until another is picked.
  const options = profiles.filter((p) => !p.retired || p.id === saved.profile?.id).map((p) => ({ value: String(p.id), label: profileLabel(p) }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setRefused(null);
    try {
      const next = await setQaSetting({ enabled, profile: profile === "" ? null : Number(profile) });
      setSaved(next);
      setEnabled(next.enabled);
      setProfile(next.profile === null ? "" : String(next.profile.id));
      snackbar.show({ message: t("settings.qa.saved"), severity: "success", testId: "qa-setting-saved" });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const off = !staff || busy;
  return (
    <Box component="form" onSubmit={(e) => void submit(e)} noValidate data-testid="qa-setting">
      <Stack sx={{ gap: 2, maxWidth: 720 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("settings.qa.intro")}</Typography>
        <SignInHint text={t("settings.qa.signIn")} testId="qa-setting-sign-in-hint" />
        <SettingsSection title={t("settings.qa.title")} description={t("settings.qa.station", { station: saved.station })} testId="qa-setting-section">
          <Stack sx={{ gap: 2 }}>
            <SwitchField
              label={t("settings.qa.enabled")}
              checked={enabled}
              onChange={setEnabled}
              help={t("settings.qa.enabledHelp")}
              size="medium"
              disabled={off}
              testId="qa-setting-enabled"
            />
            <SelectField
              label={t("settings.qa.profile")}
              value={profile}
              onChange={setProfile}
              emptyOption={t("settings.qa.profileNone", { model: saved.default_model || "sonnet" })}
              options={options}
              helperText={t("settings.qa.profileHelp")}
              disabled={off}
              optionDir="ltr"
              fullWidth
              testId="qa-setting-profile"
            />
            {saved.updated !== null && saved.updated_by !== "" && (
              <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="qa-setting-updated">
                {t("settings.qa.updated", { by: saved.updated_by, when: when(saved.updated) })}
              </Typography>
            )}
          </Stack>
        </SettingsSection>
        {refused !== null && (
          <InlineAlert severity="error" title={t("settings.qa.refused")} testId="qa-setting-refused">
            <span dir="auto">{refused}</span>
          </InlineAlert>
        )}
        {staff && (
          <Box>
            <Button type="submit" variant="contained" disabled={busy || !dirty} aria-busy={busy || undefined} data-testid="qa-setting-save">
              {t("settings.qa.save")}
            </Button>
          </Box>
        )}
      </Stack>
    </Box>
  );
}
