import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import { CREDENTIAL_KEYS, getCredentialProfiles, updateCredentialProfile, type CredentialKey, type CredentialProfile } from "../../api/credentialProfiles";
import {
  LOCAL_KEYS, fieldErrors, setCredentials, writeSecrets,
  type CredentialOffer, type CredentialSource, type FieldErrors, type LocalKey, type SecretState, type Secrets, type Setup,
} from "../../api/setup";
import { InlineAlert, StateBadge, useSnackbar, type StateBadgeState } from "../../design-system/components/feedback";
import { SettingsSection } from "../../design-system/components/forms";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import { useLoad } from "../shared/useLoad";

const STATE: Record<SecretState, StateBadgeState> = { set: "done", placeholder: "waiting", unset: "idle" };
const EMPTY = Object.fromEntries(LOCAL_KEYS.map((k) => [k, ""])) as Record<LocalKey, string>;
const isCredential = (key: LocalKey): key is CredentialKey => (CREDENTIAL_KEYS as readonly string[]).includes(key);

type Props = {
  slug: string;
  initial: Secrets;
  staff: boolean;
  /** The profile the team file names (`JST_CREDENTIALS`), "" for none. */
  named?: string;
  /** statuscheck's credentials row, as the latest check read it. */
  source?: CredentialSource | null;
  /** The complete profiles for the project's GitHub owner. */
  offers?: CredentialOffer[];
  /** After the source changed: the setup as it is now (a check is queued). */
  onSource?: (setup: Setup) => void;
  /** The local file's keys as a write left them (the Setup tab's badges follow them). */
  onSaved?: (secrets: Secrets) => void;
};

/**
 * **The credentials** (JSW-37), write-only (principle 5): from the project's own `.jst/jira-sdlc-tools.local.env`, or
 * from the credential profile its team file names (`JST_CREDENTIALS`), one source for the whole group. The top says
 * which one statuscheck's `credentials` row read, and offers the profiles for the project's GitHub owner. Each key
 * shows only whether it is set, still the template's placeholder, or unset — never a value. A filled field is sent
 * and then cleared; an empty one keeps what the file has. On a profile, the credential fields write the profile (every
 * project using it gets the change) and the others the local file.
 */
export default function SecretsForm({ slug, initial, staff, named = "", source = null, offers = [], onSource, onSaved }: Props) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [state, setState] = useState(initial);
  const [inputs, setInputs] = useState(EMPTY);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // The named profile as this form last wrote it; before that, as listed (staff only: the listing is).
  const [written, setWritten] = useState<CredentialProfile | null>(null);
  const filled = LOCAL_KEYS.filter((k) => inputs[k].trim() !== "");
  useUnsavedWorkGuard(filled.length > 0);
  const onProfile = named !== "";
  const listed = useLoad(
    () => (onProfile && staff ? getCredentialProfiles().then((all) => all.profiles.find((p) => p.name === named) ?? null) : Promise.resolve(null)),
    `credential-profile:${named}:${staff}`,
  );
  const profile = written?.name === named ? written : (listed.data ?? null);

  const keyState = (key: LocalKey, local: SecretState): SecretState =>
    onProfile && isCredential(key) ? (profile?.keys.find((k) => k.key === key)?.state ?? "unset") : local;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setErrors({});
    const toProfile = onProfile ? filled.filter(isCredential) : [];
    const toLocal = filled.filter((k) => !toProfile.includes(k as CredentialKey));
    try {
      if (toProfile.length > 0) setWritten(await updateCredentialProfile(named, Object.fromEntries(toProfile.map((k) => [k, inputs[k]]))));
      if (toLocal.length > 0) {
        const next = await writeSecrets(slug, Object.fromEntries(toLocal.map((k) => [k, inputs[k]])));
        setState(next);
        onSaved?.(next);
      }
      setInputs(EMPTY);
      snackbar.show({ message: t(toProfile.length > 0 ? "setup.secrets.savedProfile" : "setup.secrets.saved", { name: named }), severity: "success", testId: "setup-secrets-saved" });
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const use = async (name: string | null) => {
    setBusy(true);
    setError(null);
    try {
      const next = await setCredentials(slug, name);
      if (next.secrets !== null) {
        setState(next.secrets);
        onSaved?.(next.secrets);
      }
      onSource?.(next);
      snackbar.show({ message: name === null ? t("setup.credentials.usedOwn") : t("setup.credentials.used", { name }), severity: "success", testId: "setup-credentials-used" });
    } catch (cause) {
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const others = offers.filter((o) => o.name !== named);
  return (
    <Box component="form" onSubmit={submit} noValidate autoComplete="off" data-testid="setup-secrets">
      <SettingsSection
        title={t("setup.secrets.title")}
        description={
          <>
            <Box component="code" dir="ltr">{state.path}</Box> — {t("setup.secrets.intro")}
          </>
        }
        testId="setup-secrets-section"
      >
        <Stack sx={{ gap: 2 }}>
          <Stack sx={{ gap: 1 }} data-testid="setup-credentials">
            <Typography variant="subtitle2">{t("setup.credentials.title")}</Typography>
            <CredentialSourceLine source={source} named={named} />
            {staff && (others.length > 0 || onProfile) && (
              <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
                {others.map((o) => (
                  <Button key={o.name} size="small" variant="outlined" disabled={busy} onClick={() => void use(o.name)} data-testid={`setup-credentials-use-${o.name}`}>
                    {t("setup.credentials.use", { name: o.name, owners: o.owners.join(" ") })}
                  </Button>
                ))}
                {onProfile && (
                  <Button size="small" disabled={busy} onClick={() => void use(null)} data-testid="setup-credentials-use-own">
                    {t("setup.credentials.useOwn")}
                  </Button>
                )}
              </Stack>
            )}
            {staff && !onProfile && others.length > 0 && (
              <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("setup.credentials.useHelp")}</Typography>
            )}
            {onProfile && state.credential_group !== "none" && (
              <InlineAlert severity="warning" testId="setup-credentials-shadowed">{t("setup.credentials.shadowed", { name: named })}</InlineAlert>
            )}
          </Stack>
          {state.tracked && <InlineAlert severity="error" testId="setup-secrets-tracked">{t("setup.secrets.tracked")}</InlineAlert>}
          {!state.exists && !onProfile && <InlineAlert severity="info" testId="setup-secrets-missing">{t("setup.secrets.missing")}</InlineAlert>}
          {state.exists && !state.ignored && !state.tracked && (
            <InlineAlert severity="warning" testId="setup-secrets-not-ignored">{t("setup.secrets.notIgnored")}</InlineAlert>
          )}
          {state.exists && !state.private && (
            <InlineAlert severity="warning" testId="setup-secrets-mode">{t("setup.secrets.mode", { mode: state.mode ?? "?" })}</InlineAlert>
          )}
          {error !== null && (
            <InlineAlert severity="error" title={t("setup.secrets.refused")} testId="setup-secrets-error">
              <span dir="auto">{error}</span>
            </InlineAlert>
          )}
          {state.keys.map(({ key, state: local, secret }) => {
            const shown = keyState(key, local);
            const inProfile = onProfile && isCredential(key);
            return (
              <Stack key={key} direction="row" sx={{ gap: 1.5, alignItems: "flex-start" }} data-testid={`setup-secret-${key}`}>
                <TextField
                  label={inProfile ? t("setup.credentials.inProfile", { key, name: named }) : key}
                  type={secret ? "password" : "text"}
                  value={inputs[key]}
                  onChange={(e) => setInputs((v) => ({ ...v, [key]: e.target.value }))}
                  placeholder={shown === "set" ? t("setup.secrets.keep") : ""}
                  error={errors[key] !== undefined}
                  helperText={errors[key] ?? t(`setup.secrets.help.${key}`)}
                  disabled={!staff || (state.tracked && !inProfile)}
                  size="small"
                  fullWidth
                  slotProps={{
                    inputLabel: { shrink: true },
                    htmlInput: {
                      dir: "ltr",
                      // Never offered to a password manager as a login, never filled from one.
                      autoComplete: secret ? "new-password" : "off",
                      spellCheck: false,
                      "data-testid": `setup-secret-${key}-input`,
                    },
                  }}
                />
                <Box sx={{ pt: 0.75, flexShrink: 0, minWidth: 120 }}>
                  <StateBadge state={STATE[shown]} label={t(`setup.secrets.state.${shown}`)} size="small" testId={`setup-secret-${key}-state`} />
                </Box>
              </Stack>
            );
          })}
          {staff && (
            <Box>
              <Button type="submit" variant="contained" disabled={busy || filled.length === 0 || state.tracked} aria-busy={busy || undefined} data-testid="setup-secrets-save">
                {t("setup.secrets.save")}
              </Button>
            </Box>
          )}
        </Stack>
      </SettingsSection>
    </Box>
  );
}

/** What statuscheck's credentials row read: the source, how it was chosen, the owners matched; or why it refused. */
function CredentialSourceLine({ source, named }: { source: CredentialSource | null; named: string }) {
  const { t } = useTranslation();
  if (source === null) {
    return (
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="setup-credentials-source">
        {named !== "" ? t("setup.credentials.namedUnchecked", { name: named }) : t("setup.credentials.unchecked")}
      </Typography>
    );
  }
  if (source.source === "error") {
    return (
      <InlineAlert severity="error" title={t("setup.credentials.refused")} testId="setup-credentials-source">
        <span dir="auto">{source.detail}</span>
        {source.remedy !== "" && <Box component="span" dir="auto" sx={{ display: "block", mt: 0.5 }}>{source.remedy}</Box>}
      </InlineAlert>
    );
  }
  return (
    <Typography variant="body2" data-testid="setup-credentials-source">
      {source.source === "project"
        ? t("setup.credentials.fromProject")
        : t("setup.credentials.fromProfile", { name: source.profile, via: source.via, owners: source.owners.join(" ") })}
    </Typography>
  );
}
