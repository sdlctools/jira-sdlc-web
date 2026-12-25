import { useMemo, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import ArrowBackRoundedIcon from "@mui/icons-material/ArrowBackRounded";

import type { ContextLevels } from "../../api/setup";
import type { UnlinkedSubagent } from "../../api/types";
import { InlineAlert } from "../../design-system/components/feedback";
import { ClampedContent } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import TranscriptView from "../shared/TranscriptView";
import type { OpenAgent } from "./PlaygroundAgents";
import { TURN_CLAMP } from "./playgroundChatState";
import { AgentContext, AgentCost, AgentModel, AgentState, AgentTime, TokensUsed } from "./subagentParts";
import { agentNow, isUnlinked, useAgentName } from "./subagentText";
import { useSubagent } from "./usePlaygroundAgents";

/** How many of its latest steps show at first: a subagent's conversation runs to hundreds. */
const STEPS = 30;

type Props = {
  instanceId: number;
  open: OpenAgent;
  onBack: () => void;
  /** What can be done with one that isn't linked. */
  action: (agent: UnlinkedSubagent) => ReactNode;
  /** The context's shares (percent) worth a warning. */
  levels: ContextLevels;
  headingLevel: "h3" | "h4";
  testId: string;
};

/**
 * **One subagent, opened** in the list's place, with a way back: its figures, what it was asked (the prompt its caller
 * wrote), then its conversation, which goes on as it works.
 */
export default function SubagentView({ instanceId, open, onBack, action, levels, headingLevel: Heading, testId }: Props) {
  const { t } = useTranslation();
  const { direction } = useTheme();
  const name = useAgentName();
  const { agent, entries, failed } = useSubagent(instanceId, open.id, open.session);
  // Its first words are its caller's: said apart, over the conversation.
  const asked = entries.findIndex((entry) => entry.kind === "user");
  const prompt = asked >= 0 && asked < 3 ? entries[asked] : null;
  const rest = useMemo(() => (prompt === null ? entries : entries.slice(asked + 1)), [entries, prompt, asked]);
  const now = agent === null ? null : agentNow(agent, t);
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5, minWidth: 0 }} data-testid={testId}>
      <Box>
        <Button autoFocus size="small" startIcon={<ArrowBackRoundedIcon style={direction === "rtl" ? { transform: "scaleX(-1)" } : undefined} />} onClick={onBack} data-testid={`${testId}-back`} sx={{ marginInlineStart: -0.75 }}>
          {t("playgrounds.agents.back")}
        </Button>
      </Box>
      {agent === null ? (
        failed ? <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.agents.openError")}</InlineAlert>
          : <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.agents.loading")}</LoadingLine>
      ) : (
        <Paper variant="outlined" sx={{ borderRadius: 2, p: { xs: 1.5, sm: 2 }, display: "flex", flexDirection: "column", gap: 1.5, minWidth: 0 }}>
          <Stack direction="row" sx={{ alignItems: "center", flexWrap: "wrap", columnGap: 1.5, rowGap: 0.5 }}>
            <Typography variant="subtitle1" component={Heading} dir="auto" sx={{ fontWeight: 600, minWidth: 0, overflowWrap: "anywhere" }} data-testid={`${testId}-name`}>{name(agent)}</Typography>
            <Box sx={{ flexGrow: 1 }} />
            <AgentModel agent={agent} testId={`${testId}-model`} />
            <Box component="span" sx={{ color: "text.secondary" }}><AgentTime agent={agent} testId={`${testId}-time`} /></Box>
            <AgentCost agent={agent} testId={`${testId}-cost`} />
            <AgentState agent={agent} testId={`${testId}-state`} />
            {isUnlinked(agent) && action(agent)}
          </Stack>
          <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 2, rowGap: 0.5, mt: -1, typography: "caption", color: "text.secondary" }}>
            <AgentContext agent={agent} levels={levels} testId={`${testId}-context`} />
            <TokensUsed tokens={agent.tokens} testId={`${testId}-tokens`} />
          </Box>
          {now !== null && (agent.state === "limit"
            ? <InlineAlert severity="warning" title={now.text} testId={`${testId}-limit`}><span dir="auto">{agent.error}</span></InlineAlert>
            : now.bad
            ? <InlineAlert severity="error" testId={`${testId}-failed`}><span dir="auto">{now.text}</span></InlineAlert>
            : <Typography variant="body2" dir="auto" sx={{ color: "text.secondary", overflowWrap: "anywhere" }} data-testid={`${testId}-now`}>{now.text}</Typography>)}
          {prompt !== null && prompt.kind === "user" && (
            <Box sx={{ bgcolor: "background.sunken", borderRadius: 2, px: 1.5, py: 1, minWidth: 0 }} data-testid={`${testId}-asked`}>
              <Typography variant="caption" component="p" sx={{ color: "text.secondary", m: 0, mb: 0.25 }}>{t("playgrounds.agents.asked")}</Typography>
              <ClampedContent collapsedHeight={TURN_CLAMP.latestMessage / 2} moreLabel={t("playgrounds.agents.showMore")} lessLabel={t("playgrounds.agents.showLess")} testId={`${testId}-asked-clamp`}>
                <MarkdownText markdown={prompt.text} headingOffset={3} dense testId={`${testId}-asked-text`} />
              </ClampedContent>
            </Box>
          )}
          <TranscriptView
            entries={rest}
            live={agent.state === "working"}
            tail={STEPS}
            label={t("playgrounds.agents.transcript")}
            emptyText={t(agent.transcript ? "playgrounds.agents.noTranscript" : "playgrounds.agents.transcriptGone")}
            testId={`${testId}-transcript`}
          />
        </Paper>
      )}
    </Box>
  );
}
