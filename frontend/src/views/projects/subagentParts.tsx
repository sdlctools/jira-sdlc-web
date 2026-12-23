import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { Subagent, SubagentState } from "../../api/types";
import { DurationText, StateBadge } from "../../design-system/components/feedback";
import type { StateBadgeState } from "../../design-system/components/feedback";
import { modelText } from "./playgroundChatState";
import { useCost } from "./subagentText";

const BADGE: Record<SubagentState, StateBadgeState> = { working: "running", finished: "done", failed: "failed", stopped: "cancelled", lost: "cancelled" };

/** How long it took, or has so far, without the time it slept until a message woke it. */
export function AgentTime({ agent, testId }: { agent: Subagent; testId: string }) {
  const { t } = useTranslation();
  if (agent.started === null) return <Muted title={t("playgrounds.agents.noTime")} testId={testId}>—</Muted>;
  const start = Date.parse(agent.started) + agent.idle_s * 1000;
  return <DurationText start={start} end={agent.state === "working" ? null : agent.ended === null ? start : Date.parse(agent.ended)} testId={testId} />;
}

export function AgentModel({ agent, testId }: { agent: Subagent; testId: string }) {
  const { t } = useTranslation();
  const text = modelText(agent);
  return text === "" ? <Muted title={t("playgrounds.agents.noModel")} testId={testId}>—</Muted> : <Muted testId={testId}>{text}</Muted>;
}

export function AgentCost({ agent, testId }: { agent: Subagent; testId: string }) {
  const { t } = useTranslation();
  const { usd } = useCost();
  return agent.cost_usd === null ? <Muted title={t("playgrounds.agents.costUnknown")} testId={testId}>—</Muted> : <Muted money testId={testId}>{usd(agent.cost_usd)}</Muted>;
}

export function AgentState({ agent, testId }: { agent: Subagent; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box component="span" title={agent.state === "lost" ? t("playgrounds.agents.lostHelp") : undefined} sx={{ display: "inline-flex" }}>
      <StateBadge state={BADGE[agent.state]} label={t(`playgrounds.agents.state.${agent.state}`)} size="small" testId={testId} />
    </Box>
  );
}

/** A figure, left to right whatever the page's direction, but for `money`, which its language writes its own way; `title` says what a dash stands for, to a reader too. */
function Muted({ children, title, money = false, testId }: { children: string; title?: string; money?: boolean; testId: string }) {
  return (
    <Typography variant="body2" component="span" dir={money ? undefined : "ltr"} title={title} aria-label={title} role={title === undefined ? undefined : "img"} sx={{ color: "text.secondary", whiteSpace: "nowrap" }} data-testid={testId}>
      {children}
    </Typography>
  );
}
