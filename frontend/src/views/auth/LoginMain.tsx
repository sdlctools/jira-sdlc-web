// copied from controlfreak@f0ef543: frontend/src/views/auth/LoginMain.tsx, then owned here
import { useState, type FormEvent } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import { useNavigate, useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";

import { ApiError } from "../../api/client";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import ScreenHeader from "../shared/ScreenHeader";
import { useAuth } from "./AuthProvider";

/** The sign-in screen (`/login?next=/decisions`). */
export default function LoginMain() {
  const { t } = useTranslation();
  const { login } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password);
      const next = searchParams.get("next");
      // A path inside the app only, never `//host` (an open redirect).
      navigate(next && next.startsWith("/") && !next.startsWith("//") ? next : "/", { replace: true });
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : t("auth.error"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Box sx={{ maxWidth: 400 }}>
      <ScreenHeader title={t("pages.login")} />
      <Box component="form" onSubmit={onSubmit} data-testid="login-form">
        <Stack sx={{ gap: 2 }}>
          {error !== null && (
            <InlineAlert severity="error" testId="login-error">
              <span dir="auto">{error}</span>
            </InlineAlert>
          )}
          <TextInputField label={t("auth.username")} value={username} onChange={setUsername} dir="ltr" testId="login-username" />
          <TextField
            label={t("auth.password")}
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            size="small"
            fullWidth
            slotProps={{ inputLabel: { shrink: true }, htmlInput: { "data-testid": "login-password", dir: "ltr", autoComplete: "current-password" } }}
          />
          <Button type="submit" variant="contained" disabled={busy || username === "" || password === ""} data-testid="login-submit">
            {busy ? t("auth.signingIn") : t("auth.submit")}
          </Button>
        </Stack>
      </Box>
    </Box>
  );
}
