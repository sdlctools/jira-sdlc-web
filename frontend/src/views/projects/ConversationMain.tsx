import { Link as RouterLink, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import ArrowBackRoundedIcon from "@mui/icons-material/ArrowBackRounded";
import { useTheme } from "@mui/material/styles";

import { ApiError } from "../../api/client";
import { getConversation, getConversationTranscript } from "../../api/workspace";
import { InlineAlert } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import { shortDate } from "../../lib/workspace/format";
import { usePageTitle } from "../main/pageTitle";
import ScreenHeader from "../shared/ScreenHeader";
import TranscriptView from "../shared/TranscriptView";
import { useLoad } from "../shared/useLoad";

/**
 * `/projects/:slug/conversations/:id` — **one synced conversation, read** (onboarding slice 4c): its
 * skill, issue and figures, then its whole session in the transcript viewer, from the app's own
 * copy of the file. A session can run more than one skill; the whole session is shown.
 */
export default function ConversationMain() {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const { slug = "", id = "" } = useParams();
  const conversationId = Number(id);
  const loaded = useLoad(
    () => Promise.all([getConversation(conversationId), getConversationTranscript(conversationId)]),
    `conversation:${id}`,
  );
  const conversation = loaded.data?.[0];
  usePageTitle(conversation?.skill || undefined);
  // The arrow points back: left in English, right in Hebrew.
  const BackIcon = <ArrowBackRoundedIcon sx={{ transform: theme.direction === "rtl" ? "scaleX(-1)" : undefined }} />;
  const back = (
    <Button component={RouterLink} to={`/projects/${slug}/conversations`} startIcon={BackIcon} data-testid="conversation-back">
      {t("conversation.back")}
    </Button>
  );

  if (loaded.loading) return <LoadingLine testId="conversation-loading">{t("conversation.loading")}</LoadingLine>;
  if (conversation === undefined || loaded.data === undefined) {
    const missing = loaded.error instanceof ApiError && loaded.error.status === 404;
    return (
      <Box sx={{ display: "flex", flexDirection: "column", gap: 2, alignItems: "flex-start" }}>
        {back}
        <InlineAlert severity={missing ? "warning" : "error"} testId="conversation-error">{t("conversation.error")}</InlineAlert>
      </Box>
    );
  }
  const found = loaded.data[1];
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, maxWidth: 1100 }}>
      <Box>{back}</Box>
      <ScreenHeader
        title={conversation.skill || conversation.session_id.slice(0, 8)}
        subtitle={
          <Box component="span" dir="ltr" data-testid="conversation-meta">
            {t("conversation.meta", {
              provider: conversation.provider,
              session: conversation.session_id.slice(0, 8),
              when: conversation.first_ts ? shortDate(conversation.first_ts, i18n.language) : "—",
            })}
            {conversation.issue_key !== "" && ` · ${conversation.issue_key}`}
          </Box>
        }
      />
      <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("conversation.wholeSession")}</Typography>
      {found.truncated && (
        <InlineAlert severity="info" testId="conversation-truncated">
          {t("conversation.truncated", { total: found.total, shown: found.entries.length })}
        </InlineAlert>
      )}
      <TranscriptView entries={found.entries} label={t("conversation.transcript")} emptyText={t("conversation.empty")} testId="conversation-transcript" />
    </Box>
  );
}
