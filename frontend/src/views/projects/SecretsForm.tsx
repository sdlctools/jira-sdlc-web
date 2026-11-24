import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";

import { refusalText } from "../../api/client";
import { LOCAL_KEYS, fieldErrors, writeSecrets, type FieldErrors, type LocalKey, type SecretState, type Secrets } from "../../api/setup";
import { InlineAlert, StateBadge, useSnackbar, type StateBadgeState } from "../../design-system/components/feedback";
import { SettingsSection } from "../../design-system/components/forms";
import { useUnsavedWorkGuard } from "../main/unsavedWork";

const STATE: Record<SecretState, StateBadgeState> = { set: "done", placeholder: "waiting", unset: "idle" };
const EMPTY = Object.fromEntries(LOCAL_KEYS.map((k) => [k, ""])) as Record<LocalKey, string>;

type Props = { slug: string; initial: Secrets; staff: boolean };

/**
 * **The secrets** (`.jst/jira-sdlc-tools.local.env`), write-only (principle 5): each key shows
 * only whether it is set, still the template's placeholder, or unset — never a value. A filled
 * field is sent and then cleared; an empty one keeps what the file has. `WORKTREES_DIR` and
 * `JIRA_ACCOUNT_URL` are not secret, and the checklist's rows show them.
 */
export default function SecretsForm({ slug, initial, staff }: Props) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [state, setState] = useState(initial);
  const [inputs, setInputs] = useState(EMPTY);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const filled = LOCAL_KEYS.filter((k) => inputs[k].trim() !== "");
  useUnsavedWorkGuard(filled.length > 0);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setErrors({});
    try {
      const next = await writeSecrets(slug, Object.fromEntries(filled.map((k) => [k, inputs[k]])));
      setState(next);
      setInputs(EMPTY);
      snackbar.show({ message: t("setup.secrets.saved"), severity: "success", testId: "setup-secrets-saved" });
    } catch (cause) {
      setErrors(fieldErrors(cause));
      setError(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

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
          {state.tracked && <InlineAlert severity="error" testId="setup-secrets-tracked">{t("setup.secrets.tracked")}</InlineAlert>}
          {!state.exists && <InlineAlert severity="info" testId="setup-secrets-missing">{t("setup.secrets.missing")}</InlineAlert>}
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
          {state.keys.map(({ key, state: keyState, secret }) => (
            <Stack key={key} direction="row" sx={{ gap: 1.5, alignItems: "flex-start" }} data-testid={`setup-secret-${key}`}>
              <TextField
                label={key}
                type={secret ? "password" : "text"}
                value={inputs[key]}
                onChange={(e) => setInputs((v) => ({ ...v, [key]: e.target.value }))}
                placeholder={keyState === "set" ? t("setup.secrets.keep") : ""}
                error={errors[key] !== undefined}
                helperText={errors[key] ?? t(`setup.secrets.help.${key}`)}
                disabled={!staff || state.tracked}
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
                <StateBadge state={STATE[keyState]} label={t(`setup.secrets.state.${keyState}`)} size="small" testId={`setup-secret-${key}-state`} />
              </Box>
            </Stack>
          ))}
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
