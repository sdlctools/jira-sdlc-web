import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { refusalText } from "../../api/client";
import type { IdeaQuestion } from "../../api/ideas";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { MarkdownText } from "../../design-system/patterns/content";
import { QUESTION_STATE } from "./ideaFormat";

type Props = {
  question: IdeaQuestion;
  /** Staff: the answer box and Withdraw are on (every write needs a staff session). */
  staff: boolean;
  /** Records the user's answer; a refusal rejects, and the card shows the server's words. */
  onAnswer: (answer: string) => Promise<void>;
  /** Given, an open question can be withdrawn (the idea's panel; not the Waiting on you page). */
  onWithdraw?: () => void;
  testId: string;
};

/**
 * **An idea's question** (JSW-53): its text and the suggested answer; open, a box to answer it in; answered, the user's
 * words with who and when (and whether a session relayed them from a chat); withdrawn, why. Shared by an idea's panel
 * and the Waiting on you page.
 */
export default function IdeaQuestionCard({ question, staff, onAnswer, onWithdraw, testId }: Props) {
  const { t, i18n } = useTranslation();
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

  const submit = () => {
    setBusy(true);
    setError(null);
    onAnswer(answer.trim()).then(() => setAnswer(""), (cause: unknown) => setError(refusalText(cause))).finally(() => setBusy(false));
  };

  return (
    <Stack component="section" aria-label={t("ideas.question.label", { n: question.number })} sx={{ gap: 1, p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }} data-testid={testId}>
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
        <Typography variant="subtitle2" component="h3">{t("ideas.question.label", { n: question.number })}</Typography>
        <StateBadge state={QUESTION_STATE[question.status]} label={t(`ideas.questionStatus.${question.status}`)} size="small" testId={`${testId}-status`} />
      </Stack>
      <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }} data-testid={`${testId}-text`}>{question.text}</Typography>
      {question.suggestion !== "" && (
        <Box>
          <Typography variant="caption" component="div" sx={{ color: "text.secondary" }}>{t("ideas.question.suggestion")}</Typography>
          <MarkdownText markdown={question.suggestion} headingOffset={3} dense testId={`${testId}-suggestion`} />
        </Box>
      )}
      {error !== null && (
        <InlineAlert severity="error" title={t("ideas.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {question.status === "open" && (
        <Stack sx={{ gap: 1 }}>
          <TextInputField label={t("ideas.question.answer")} helperText={t("ideas.form.markdown")} value={answer} onChange={setAnswer}
            multiline rows={3} dir="auto" disabled={!staff} testId={`${testId}-answer`} />
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
            <Button size="small" variant="contained" onClick={submit} disabled={!staff || busy || answer.trim() === ""} data-testid={`${testId}-submit`}>
              {t("ideas.question.submit")}
            </Button>
            {onWithdraw !== undefined && (
              <Button size="small" variant="outlined" onClick={onWithdraw} disabled={!staff || busy} data-testid={`${testId}-withdraw`}>
                {t("ideas.question.withdraw")}
              </Button>
            )}
          </Stack>
        </Stack>
      )}
      {question.status === "answered" && (
        <Box data-testid={`${testId}-answered`}>
          <MarkdownText markdown={question.answer} headingOffset={3} dense testId={`${testId}-answer-text`} />
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 0.5 }}>
            <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-answered-by`}>
              {t("ideas.question.answeredBy", { who: question.answered_by })}{" "}
              {question.answered_at !== null && <span dir="ltr">{when(question.answered_at)}</span>}
            </Typography>
            {question.relayed && <Chip size="small" variant="outlined" label={t("ideas.question.relayed")} data-testid={`${testId}-relayed`} />}
          </Stack>
        </Box>
      )}
      {question.status === "withdrawn" && question.withdraw_reason !== "" && (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-withdrawn`}>
          {t("ideas.question.withdrawnBecause")} <span dir="auto">{question.withdraw_reason}</span>
        </Typography>
      )}
    </Stack>
  );
}
