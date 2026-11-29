import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link as RouterLink } from "react-router";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";

import { refusalText } from "../../api/client";
import { getProjectProfiles, PROFILE_ROLES, setProjectProfiles, type ProfileRole, type ProjectProfiles } from "../../api/profiles";
import { InlineAlert, useSnackbar } from "../../design-system/components/feedback";
import { SelectField, SettingsSection } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useLoad } from "../shared/useLoad";
import { profileLabel } from "./profileLabel";

type Choice = Record<ProfileRole, string>;

const choiceOf = (data: ProjectProfiles): Choice =>
  Object.fromEntries(PROFILE_ROLES.map((role) => {
    const profile = data.defaults[role] ?? null;
    return [role, profile === null ? "" : String(profile.id)];
  })) as Choice;

/**
 * **The project's default worker profile per role** (JSW-20): a run of that role gets it unless staff pick another for
 * the run; none = the CLI's default model (for QA, JSW-51: this station's QA profile, else Sonnet). Landing and the
 * manager have no run yet: their defaults are kept for when they do. The profiles themselves are the workspace's (Settings → Worker profiles).
 */
export default function RoleProfilesForm({ slug, staff }: { slug: string; staff: boolean }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getProjectProfiles(slug), `role-profiles:${slug}`);
  if (loaded.loading) return <LoadingLine testId="setup-profiles-loading">{t("setup.profiles.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId="setup-profiles-error">{t("setup.profiles.error")}</InlineAlert>;
  return <RoleProfilesBody slug={slug} staff={staff} initial={loaded.data} />;
}

function RoleProfilesBody({ slug, staff, initial }: { slug: string; staff: boolean; initial: ProjectProfiles }) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState(() => choiceOf(initial));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const before = choiceOf(saved);
  const dirty = PROFILE_ROLES.some((role) => values[role] !== before[role]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const changed = Object.fromEntries(PROFILE_ROLES.filter((role) => values[role] !== before[role])
        .map((role) => [role, values[role] === "" ? null : Number(values[role])]));
      const next = await setProjectProfiles(slug, changed);
      setSaved(next);
      setValues(choiceOf(next));
      snackbar.show({ message: t("setup.profiles.saved"), severity: "success", testId: "setup-profiles-saved" });
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Box component="form" onSubmit={submit} noValidate data-testid="setup-profiles">
      <SettingsSection
        title={t("setup.profiles.title")}
        description={
          <>
            {t("setup.profiles.intro")}{" "}
            <Link component={RouterLink} to="/settings/profiles">{t("setup.profiles.manage")}</Link>
          </>
        }
        testId="setup-profiles-section"
      >
        <Stack sx={{ gap: 2 }}>
          {error !== null && (
            <InlineAlert severity="error" title={t("setup.profiles.refused")} testId="setup-profiles-refused">
              <span dir="auto">{error}</span>
            </InlineAlert>
          )}
          <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" } }}>
            {PROFILE_ROLES.map((role) => {
              const current = saved.defaults[role] ?? null;
              // A retired default stays shown as such: runs of its role get the CLI's default until another is set.
              const options = saved.profiles.filter((p) => !p.retired || p.id === current?.id)
                .map((p) => ({ value: String(p.id), label: p.retired ? t("setup.profiles.retired", { profile: profileLabel(p) }) : profileLabel(p) }));
              return (
                <SelectField
                  key={role}
                  label={t(`setup.profiles.roles.${role}`)}
                  value={values[role]}
                  onChange={(next) => setValues((v) => ({ ...v, [role]: next }))}
                  emptyOption={t("setup.profiles.none")}
                  options={options}
                  helperText={current?.retired ? t("setup.profiles.retiredHelp") : t(`setup.profiles.help.${role}`)}
                  disabled={!staff}
                  optionDir="ltr"
                  fullWidth
                  testId={`setup-profiles-${role}`}
                />
              );
            })}
          </Box>
          {staff && (
            <Box>
              <Button type="submit" variant="contained" disabled={busy || !dirty} aria-busy={busy || undefined} data-testid="setup-profiles-save">
                {t("setup.profiles.save")}
              </Button>
            </Box>
          )}
        </Stack>
      </SettingsSection>
    </Box>
  );
}
