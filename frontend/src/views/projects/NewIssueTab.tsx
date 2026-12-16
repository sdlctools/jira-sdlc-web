import { useState } from "react";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { planPrompt } from "../../api/backlog";
import { refusalText } from "../../api/client";
import { listEpics } from "../../api/epics";
import { getTeams } from "../../api/teams";
import { InlineAlert } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { useUnsavedWorkGuard } from "../main/unsavedWork";
import SignInHint from "../shared/SignInHint";
import { useLoad } from "../shared/useLoad";

/**
 * **New issue** (JSW-145, `/projects/<slug>/new-issue`): the user's prompt, the team it is planned with (preset to the
 * station's default, as Plan it presets it) and an optional epic of the project's, made into a request holding only the
 * text and planned at once: the assigner's run is the planning stage, and its cards ask what is unclear. Then the
 * request's panel on the Backlog tab. A refusal leaves no request: the text stays, with the reason. A tab, not a
 * dialog: attachments come to it later.
 */
export default function NewIssueTab({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const staff = useIsStaff();
  const navigate = useNavigate();
  const teams = useLoad(() => getTeams(), "new-issue-teams");
  const epics = useLoad(() => listEpics(slug), `new-issue-epics:${slug}`);
  const [text, setText] = useState("");
  const [pickedTeam, setPickedTeam] = useState<string | null>(null);
  const [epic, setEpic] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useUnsavedWorkGuard(text.trim() !== "" && !sending);

  const station = teams.data;
  // Preset to the station's default team; "" when it has none (the built-in default).
  const team = pickedTeam ?? (station?.default == null ? "" : String(station.default));
  const canPlan = staff && station !== undefined && text.trim() !== "" && !sending;

  const plan = () => {
    setSending(true);
    setError(null);
    planPrompt(slug, { text, epic: epic === "" ? null : epic, team: team === "" ? null : Number(team) }).then(
      (req) => void navigate(`/projects/${slug}/backlog?request=${req.id}`),
      (cause: unknown) => {
        setSending(false);
        setError(refusalText(cause));
      },
    );
  };

  return (
    <Box
      component="form"
      onSubmit={(event) => {
        event.preventDefault();
        if (canPlan) plan();
      }}
      aria-label={t("newIssue.formLabel")}
      data-testid="new-issue"
      sx={{ display: "flex", flexDirection: "column", gap: 2, maxWidth: 880 }}
    >
      <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("newIssue.intro")}</Typography>
      {error !== null && (
        <InlineAlert severity="error" title={t("newIssue.refused")} testId="new-issue-refused">
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      <TextInputField label={t("newIssue.prompt")} helperText={t("newIssue.promptHelp")} value={text} onChange={setText}
        multiline rows={8} dir="auto" disabled={sending} testId="new-issue-prompt" />
      {teams.loading && <LoadingLine testId="new-issue-loading">{t("newIssue.loading")}</LoadingLine>}
      {!teams.loading && station === undefined && (
        <InlineAlert severity="error" testId="new-issue-teams-error">{t("newIssue.teamsError")}</InlineAlert>
      )}
      {epics.error !== undefined && (
        <InlineAlert severity="warning" testId="new-issue-epics-error">{t("newIssue.epicsError")}</InlineAlert>
      )}
      <Stack direction={{ xs: "column", sm: "row" }} sx={{ gap: 2 }}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <SelectField
            label={t("newIssue.team", { station: station?.station ?? "" })}
            value={team}
            onChange={setPickedTeam}
            // Without a default team, none sent means the built-in default; with one, it means that team.
            emptyOption={station?.default === null ? t("backlog.request.planDialog.builtin") : undefined}
            options={(station?.teams ?? []).map((one) => ({ value: String(one.id), label: one.name }))}
            disabled={station === undefined || sending}
            optionDir="ltr"
            fullWidth
            testId="new-issue-team"
          />
        </Box>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <SelectField
            label={t("newIssue.epic")}
            value={epic}
            onChange={setEpic}
            emptyOption={t("newIssue.noEpic")}
            options={(epics.data?.epics ?? []).map((one) => ({ value: one.key, label: `${one.key} · ${one.summary}` }))}
            helperText={t("newIssue.epicHelp")}
            disabled={epics.data === undefined || sending}
            optionDir="auto"
            fullWidth
            testId="new-issue-epic"
          />
        </Box>
      </Stack>
      <Box>
        <Button type="submit" variant="contained" disabled={!canPlan} data-testid="new-issue-plan">
          {sending ? t("newIssue.planning") : t("newIssue.plan")}
        </Button>
      </Box>
      <SignInHint text={t("newIssue.signIn")} testId="new-issue-sign-in-hint" />
    </Box>
  );
}
