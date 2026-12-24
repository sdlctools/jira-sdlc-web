import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { PanelTabs, tabPanelProps } from "../../design-system/components/tabs";
import { fullNumber } from "../../lib/workspace/format";
import PlaygroundAgents, { type OpenAgent } from "./PlaygroundAgents";
import PlaygroundChat, { type TurnAgents } from "./PlaygroundChat";
import PlaygroundRuns from "./PlaygroundRuns";
import { useCost } from "./subagentText";
import { useOpenChat, type OpenChatRead } from "./useOpenChat";
import { usePlaygroundAgents, type PlaygroundAgentsRead } from "./usePlaygroundAgents";

const VIEWS = ["chats", "runs", "subagents"] as const;
type View = (typeof VIEWS)[number];
const isView = (v: string | null): v is View => VIEWS.includes(v as View);

type Props = {
  slug: string;
  instanceId: number;
  staff: boolean;
  /** The playground's worktree is gone, or it was converted to an issue: read, never sent to nor linked to. */
  readOnly?: boolean;
  /** Its subagents, read by the screen (`usePlaygroundAgents`): its other panel waits for them too. */
  agents: PlaygroundAgentsRead;
  /** Which chat is open, read by the screen (`useOpenChat`). */
  chat: OpenChatRead;
  /** The screen lists the chats beside this (`PlaygroundChats`). */
  listed?: boolean;
  onTurnEnded?: () => void;
  headingLevel?: "h2" | "h3";
  /** The chats' test id; the tabs' is `<testId>-tabs`, the subagents' `<testId>-agents`. */
  testId: string;
};

/** The address of a chat's place among these tabs: the Chats tab, no subagent open. */
export const chatsView = (params: URLSearchParams) => {
  const q = new URLSearchParams(params);
  q.set("view", "chats");
  q.delete("agent");
  return q;
};

/**
 * **What was said and done in a playground**: three tabs in one column, its **Chats** (`PlaygroundChat`), its **Runs**
 * (`PlaygroundRuns`: every turn and conversion as an issue's runs are) and its **Subagents** (`PlaygroundAgents`), each with its count, and what the playground cost beside them. The tab, and the
 * subagent that is open, are in the address (`?view=subagents&agent=<session>/<id>`), so a link opens them and Back
 * leaves them. The chat stays mounted under the other tab: what is being written waits there.
 */
export default function PlaygroundTalk({ slug, instanceId, staff, readOnly = false, agents, chat, listed = false, onTurnEnded, headingLevel = "h2", testId }: Props) {
  const { t, i18n } = useTranslation();
  const [params, setParams] = useSearchParams();
  const { data } = agents;
  // A playground a lead alone worked in, kept: what there is to read is its subagents.
  const opening: View = readOnly && data !== undefined && data.chats === 0 && data.agents > 0 ? "subagents" : "chats";
  const asked = params.get("view");
  const [session, id] = (params.get("agent") ?? "").split("/");
  const open: OpenAgent | null = session && id ? { session, id } : null;
  const view: View = isView(asked) ? asked : open !== null ? "subagents" : opening;
  const [at, setAt] = useState<number | null>(null);
  const go = (next: View, agent: OpenAgent | null = null, replace = true) =>
    setParams((now) => {
      const q = new URLSearchParams(now);
      q.set("view", next);
      if (agent === null) q.delete("agent");
      else q.set("agent", `${agent.session}/${agent.id}`);
      return q;
    }, { replace });

  const turns = useMemo(() => {
    const found = new Map<number, { count: number; working: number }>();
    for (const batch of data?.callers.flatMap((c) => c.batches) ?? []) {
      if (batch.run !== null) found.set(batch.run, { count: batch.agents.length, working: batch.agents.filter((a) => a.state === "working").length });
    }
    return found;
  }, [data]);
  const ofTurn: TurnAgents = { of: (turn) => turns.get(turn) ?? null, open: (turn) => { setAt(turn); go("subagents"); } };
  const n = (count: number) => fullNumber(count, i18n.language);
  const tabsId = `${testId}-tabs`;
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }} data-testid={`${testId}-talk`}>
      <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 2, rowGap: 0.5, borderBottom: 1, borderColor: "divider", minWidth: 0, "& .MuiTabs-root": { borderBottom: 0 }, "& .MuiTab-root": { px: 2 } }}>
        <PanelTabs
          tabs={[
            { id: "chats", label: data === undefined ? t("playgrounds.agents.tabChats") : t("playgrounds.agents.tabChatsCount", { n: n(data.chats) }) },
            { id: "runs", label: data === undefined ? t("playgrounds.runs.tab") : t("playgrounds.runs.tabCount", { n: n(data.runs) }) },
            { id: "subagents", label: data === undefined ? t("playgrounds.agents.tab") : t("playgrounds.agents.tabCount", { n: n(data.agents) }) },
          ]}
          value={view}
          onChange={(next) => { setAt(null); go(next as View); }}
          size="tall"
          fullWidth={false}
          ariaLabel={t("playgrounds.agents.tabs")}
          idPrefix={tabsId}
          testId={tabsId}
        />
        {data !== undefined && <Total cost={data.cost} testId={`${testId}-total`} />}
      </Box>
      <Box {...tabPanelProps(tabsId, "chats")} hidden={view !== "chats"} sx={{ minWidth: 0 }}>
        <PlaygroundChat slug={slug} instanceId={instanceId} staff={staff} readOnly={readOnly} onTurnEnded={onTurnEnded} agents={ofTurn} read={chat} listed={listed} visible={view === "chats"} headingLevel={headingLevel} testId={testId} />
      </Box>
      <Box {...tabPanelProps(tabsId, "runs")} hidden={view !== "runs"} sx={{ minWidth: 0 }}>
        {view === "runs" && (
          <PlaygroundRuns slug={slug} instanceId={instanceId} onOpenChat={(id) => { void chat.show(id); go("chats"); }} headingLevel={headingLevel === "h2" ? 2 : 3} testId={`${testId}-runs`} />
        )}
      </Box>
      <Box {...tabPanelProps(tabsId, "subagents")} hidden={view !== "subagents"} sx={{ minWidth: 0 }}>
        {view === "subagents" && (
          <PlaygroundAgents
            instanceId={instanceId}
            read={agents}
            open={open}
            onOpen={(agent) => go("subagents", agent, false)}
            at={open === null ? at : null}
            staff={staff}
            closed={readOnly}
            headingLevel={headingLevel === "h2" ? "h3" : "h4"}
            testId={`${testId}-agents`}
          />
        )}
      </Box>
    </Box>
  );
}

/** The same for a screen with nothing else of the playground's: a converted one's, on its issue's view. */
export function KeptTalk({ slug, instanceId, staff, headingLevel, testId }: Pick<Props, "slug" | "instanceId" | "staff" | "headingLevel" | "testId">) {
  const agents = usePlaygroundAgents(slug, instanceId);
  const chat = useOpenChat(instanceId);
  return <PlaygroundTalk slug={slug} instanceId={instanceId} staff={staff} readOnly agents={agents} chat={chat} headingLevel={headingLevel} testId={testId} />;
}

/** "This playground: $13.30": its chats', and the leads' subagents linked to it, each dollar once. Nothing before
 * anything cost; "at least" while a part of it isn't known. */
function Total({ cost, testId }: { cost: { cost_usd: number | null; unknown: number }; testId: string }) {
  const { t } = useTranslation();
  const { known } = useCost();
  if (cost.cost_usd === null && cost.unknown === 0) return null;
  return (
    <Typography variant="body2" sx={{ color: "text.secondary", marginInlineStart: "auto", py: 0.5 }} title={t(cost.unknown > 0 ? "playgrounds.agents.totalUnknown" : "playgrounds.agents.totalHelp")} data-testid={testId}>
      {t("playgrounds.agents.total")}{" "}
      <Box component="strong" sx={{ color: "text.primary" }}>{cost.cost_usd === null ? t("playgrounds.agents.costUnknown") : known(cost.cost_usd, cost.unknown)}</Box>
    </Typography>
  );
}
