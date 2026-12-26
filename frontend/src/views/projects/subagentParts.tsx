import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import ButtonBase from "@mui/material/ButtonBase";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import type { ContextLevels } from "../../api/setup";
import type { Subagent, SubagentCaller, SubagentState, SubagentTokens } from "../../api/types";
import { MeterChip } from "../../design-system/components/charts";
import { DurationText, StateBadge } from "../../design-system/components/feedback";
import type { StateBadgeState } from "../../design-system/components/feedback";
import { compactNumber, fullNumber } from "../../lib/workspace/format";
import { modelText } from "./playgroundChatState";
import { useCost } from "./subagentText";

const BADGE: Record<SubagentState, StateBadgeState> = { working: "running", finished: "done", limit: "waiting", failed: "failed", stopped: "cancelled", lost: "cancelled" };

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

/** How full its conversation is, now or at its end, as the chat's header shows a chat's. */
export function AgentContext({ agent, levels, testId }: { agent: Subagent; levels: ContextLevels; testId: string }) {
  const { t } = useTranslation();
  return <Context of={agent} caption={t("playgrounds.agents.context")} help={agent.state === "working" ? "contextNow" : "contextEnd"} levels={levels} testId={testId} />;
}

/** A caller's own: the chat's, or the lead session's, named so. */
export function CallerContext({ caller, levels, testId }: { caller: SubagentCaller; levels: ContextLevels; testId: string }) {
  const { t } = useTranslation();
  return <Context of={caller} caption={t(caller.kind === "chat" ? "playgrounds.agents.contextOfChat" : "playgrounds.agents.contextOfLead")} help={null} levels={levels} testId={testId} />;
}

/** `help`: which sentence its exact numbers are said in; null: the chat header's. */
function Context({ of: { context, window: holds, limit = null }, caption, help, levels, testId }: { of: Pick<Subagent, "context" | "window"> & { limit?: number | null }; caption: string; help: "contextNow" | "contextEnd" | null; levels: ContextLevels; testId: string }) {
  const { t, i18n } = useTranslation();
  const window = limit ?? holds;  // a chat's own limit, else what its model can hold
  if (context === null) {
    return (
      <Typography variant="caption" component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.75, height: 24, color: "text.secondary", whiteSpace: "nowrap" }} data-testid={testId}>
        {caption} <span role="img" aria-label={t("playgrounds.agents.noContext")} title={t("playgrounds.agents.noContext")}>—</span>
      </Typography>
    );
  }
  const size = (v: number) => compactNumber(v, i18n.language);
  const exact = { context: fullNumber(context, i18n.language), window: window === null ? "" : fullNumber(window, i18n.language) };
  return (
    <MeterChip
      plain
      value={context}
      max={window}
      label={caption}
      caption={caption}
      text={window === null ? size(context) : t("playgrounds.chat.contextOf", { context: size(context), window: size(window) })}
      description={help === null ? t(window === null ? "playgrounds.chat.contextHelpNoWindow" : limit === null ? "playgrounds.chat.contextHelp" : "playgrounds.chat.contextHelpLimit", exact)
        : t(window === null ? `playgrounds.agents.${help}NoWindow` : `playgrounds.agents.${help}`, exact)}
      warnAt={levels.warn / 100}
      highAt={levels.high / 100}
      testId={testId}
    />
  );
}

const PARTS = ["input", "cache_read", "cache_write", "output"] as const;

/**
 * All the tokens used, short, with their four parts on hover, on focus and by a touch. A button, for the keyboard and the
 * finger to reach it: a press on it is its own, never the row's around it. `unknown`: how many subagents' aren't in the
 * sum; null: it is one subagent's.
 */
export function TokensUsed({ tokens, unknown = null, testId }: { tokens: SubagentTokens | null; unknown?: number | null; testId: string }) {
  const { t, i18n } = useTranslation();
  if (tokens === null) return <Muted title={t("playgrounds.agents.noTokens")} testId={testId}>—</Muted>;
  const words = t("playgrounds.agents.tokens", { n: compactNumber(tokens.total, i18n.language) });
  return (
    <Tooltip
      describeChild
      enterTouchDelay={0}
      leaveTouchDelay={8000}
      slotProps={{ popper: { onClick: (event) => event.stopPropagation() }, tooltip: { dir: i18n.dir(), sx: { p: 1.25, maxWidth: 320 } } }}
      title={
        <Box data-testid={`${testId}-parts`}>
          <Box component="strong">{t(unknown === null ? "playgrounds.agents.tokensOfOne" : "playgrounds.agents.tokensOfAll")}</Box>
          <Box component="dl" sx={{ m: 0, my: 0.5, display: "grid", gridTemplateColumns: "1fr auto", columnGap: 2, rowGap: 0.25 }}>
            {PARTS.map((part) => (
              <Box key={part} sx={{ display: "contents" }}>
                <dt>{t(`playgrounds.agents.tokenParts.${part}`)}</dt>
                <Box component="dd" sx={{ m: 0, textAlign: "end", fontVariantNumeric: "tabular-nums" }}>{fullNumber(tokens[part], i18n.language)}</Box>
              </Box>
            ))}
          </Box>
          {t("playgrounds.agents.tokensHelp")}{unknown !== null && unknown > 0 && <> {t("playgrounds.agents.tokensSome")}</>}
        </Box>
      }
    >
      <ButtonBase
        disableRipple
        onClick={(event) => event.stopPropagation()}
        sx={{ font: "inherit", color: "inherit", whiteSpace: "nowrap", minHeight: 24, borderRadius: 0.5, cursor: "help", verticalAlign: "baseline", textDecoration: "underline dotted", textDecorationColor: "action.disabled", textUnderlineOffset: 3 }}
        data-testid={testId}
      >
        {unknown !== null && unknown > 0 ? t("playgrounds.agents.atLeast", { cost: words }) : words}
      </ButtonBase>
    </Tooltip>
  );
}

export function AgentState({ agent, testId }: { agent: Subagent; testId: string }) {
  const { t } = useTranslation();
  const help = agent.state === "lost" ? t("playgrounds.agents.lostHelp") : agent.state === "limit" ? t("playgrounds.agents.limitStopped") : undefined;
  return (
    <Box component="span" title={help} sx={{ display: "inline-flex" }}>
      <StateBadge state={BADGE[agent.state]} label={t(`playgrounds.agents.state.${agent.state === "working" && agent.resumed === true ? "resumed" : agent.state}`)} size="small" testId={testId} />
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
