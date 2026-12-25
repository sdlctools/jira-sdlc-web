import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import AccountTreeRoundedIcon from "@mui/icons-material/AccountTreeRounded";
import AddLinkRoundedIcon from "@mui/icons-material/AddLinkRounded";

import { refusalText } from "../../api/client";
import type { PlaygroundAgents as Read, Subagent, SubagentBatch, SubagentCaller, UnlinkedSubagent } from "../../api/types";
import type { ContextLevels } from "../../api/setup";
import { linkPlaygroundAgent } from "../../api/workspace";
import { InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { ExpandToggle } from "../../design-system/components/navigation";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import SubagentView from "./SubagentView";
import { CONTEXT_LEVELS_DEFAULT } from "../shared/runNumbers";
import { useSubagentBlocks, workingIn } from "./subagentBlocks";
import { AgentContext, AgentCost, AgentModel, AgentState, AgentTime, CallerContext, TokensUsed } from "./subagentParts";
import { agentNow, useAgentName, useCost } from "./subagentText";
import type { PlaygroundAgentsRead } from "./usePlaygroundAgents";

/** Which subagent is open: its id and its session's. */
export type OpenAgent = { id: string; session: string };

type Props = {
  instanceId: number;
  read: PlaygroundAgentsRead;
  open: OpenAgent | null;
  onOpen: (agent: OpenAgent | null) => void;
  /** The turn whose batch the reader came for, from its message in the chat: scrolled to and focused. */
  at: number | null;
  staff: boolean;
  /** Discarded, or converted: read only, nothing more is linked. */
  closed: boolean;
  headingLevel: "h3" | "h4";
  testId: string;
};

/**
 * **A playground's subagents** (`core/playground_agents.py`): a group per caller (a chat of this playground, or a lead
 * session, which works from its own folder), in it a batch per message that started them, in it a row per subagent:
 * what it was given, on which model, how long, what it cost, how it stands and what it is doing now; under those, how
 * full its context is and all the tokens it used. A chat's are a part of its cost; a lead's are added to the
 * playground's. A caller's group opens and closes by its header (`subagentBlocks.ts`), which says the caller's own
 * context and what its subagents used together. A row opens its conversation in the same place. At the bottom, the leads' subagents that edited files here and nobody linked, with Link it: not counted until then.
 */
export default function PlaygroundAgents({ instanceId, read, open, onOpen, at, staff, closed, headingLevel, testId }: Props) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const name = useAgentName();
  const [linking, setLinking] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const from = useRef<string | null>(null);
  // Back from one: the reader is where they left, on its row.
  useEffect(() => {
    if (open !== null) from.current = rowId(testId, open);
    else if (from.current !== null) {
      document.getElementById(from.current)?.focus();
      from.current = null;
    }
  }, [open, testId]);
  const { data, error, load } = read;
  const levels = data?.context_levels ?? CONTEXT_LEVELS_DEFAULT;
  const blocks = useSubagentBlocks(instanceId, data?.callers ?? NONE, (caller) => caller.batches.some((batch) =>
    (at !== null && batch.run === at) || (open !== null && batch.agents.some((a) => a.id === open.id && a.session === open.session))));
  const loaded = data !== undefined;
  useEffect(() => {
    if (at === null || !loaded) return;
    const batch = document.getElementById(`${testId}-batch-${at}`);
    batch?.scrollIntoView?.({ block: "center" });
    batch?.focus({ preventScroll: true });
  }, [at, loaded, testId]);

  const link = (agent: Pick<Subagent, "id" | "session" | "description">) => {
    setLinking(agent.id);
    setRefused(null);
    void linkPlaygroundAgent(instanceId, agent.id, agent.session).then(
      () => {
        snackbar.show({ message: t("playgrounds.agents.linked", { name: name(agent) }), severity: "success", testId: `${testId}-linked` });
        return load();
      },
      (cause: unknown) => setRefused(refusalText(cause)),
    ).finally(() => setLinking(null));
  };
  const linkButton = (agent: UnlinkedSubagent) => closed ? null : (
    <Button
      size="small"
      variant="outlined"
      startIcon={<AddLinkRoundedIcon />}
      disabled={!staff || linking !== null}
      onClick={() => link(agent)}
      aria-label={t("playgrounds.agents.linkName", { name: name(agent) })}
      data-testid={`${testId}-link-${agent.id}`}
    >
      {t("playgrounds.agents.link")}
    </Button>
  );
  const refusal = refused !== null && (
    <InlineAlert severity="error" title={t("playgrounds.agents.linkRefused")} onClose={() => setRefused(null)} testId={`${testId}-link-refused`}><span dir="auto">{refused}</span></InlineAlert>
  );

  if (open !== null) {
    return (
      <Box sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
        {refusal}
        <SubagentView key={`${open.session}/${open.id}`} instanceId={instanceId} open={open} onBack={() => onOpen(null)} action={linkButton} levels={levels} headingLevel={headingLevel} testId={`${testId}-one`} />
      </Box>
    );
  }
  if (data === undefined) {
    if (error === undefined) return <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.agents.loading")}</LoadingLine>;
    return <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.agents.loadError")}</InlineAlert>;
  }
  const names = namesOf(data);
  const row = (agent: Subagent | UnlinkedSubagent, under: string | null, action?: ReactNode) => (
    <AgentRow key={`${agent.session}/${agent.id}`} agent={agent} under={under} action={action} levels={levels} onOpen={() => onOpen({ id: agent.id, session: agent.session })} listId={testId} />
  );
  const startedBy = (agent: Subagent) => (agent.parent === "" ? null : t("playgrounds.agents.startedBy", { name: names.get(agent.parent) ?? agent.parent.slice(0, 8) }));

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0, containerType: "inline-size" }} data-testid={testId}>
      {data.holding.length > 0 && (
        <InlineAlert severity="warning" testId={`${testId}-holding`}>
          <strong>{t("playgrounds.agents.holding", { count: data.holding.length })}</strong> {!closed && t("playgrounds.agents.holdingWaits")}
        </InlineAlert>
      )}
      {refusal}
      {data.callers.length === 0 && data.unlinked.length === 0 && (
        <EmptyState icon={<AccountTreeRoundedIcon />} testId={`${testId}-empty`}>
          {closed ? t("playgrounds.agents.emptyKept") : <>{t("playgrounds.agents.empty")}<br />{t("playgrounds.agents.emptyHelp")}</>}
        </EmptyState>
      )}
      {data.callers.map((caller) => (
        <Group
          key={`${caller.kind}-${caller.id}`}
          {...callerHead(caller, t)}
          working={workingIn(caller)}
          side={<CallerCost caller={caller} testId={`${testId}-${caller.kind}-${caller.id}-cost`} />}
          under={<CallerContext caller={caller} levels={levels} testId={`${testId}-${caller.kind}-${caller.id}-context`} />}
          expanded={blocks.isOpen(caller)}
          onToggle={() => blocks.toggle(caller)}
          headingLevel={headingLevel}
          testId={`${testId}-${caller.kind}-${caller.id}`}
        >
          {caller.batches.map((batch) => (
            <Fragment key={batch.id}>
              <BatchLine batch={batch} id={`${testId}-batch-${batch.run ?? batch.id}`} />
              <Rows>{batch.agents.map((agent) => row(agent, startedBy(agent)))}</Rows>
            </Fragment>
          ))}
        </Group>
      ))}
      {data.unlinked.length > 0 && !closed && (
        <Group title={t("playgrounds.agents.unlinked")} side={t("playgrounds.agents.unlinkedHelp")} headingLevel={headingLevel} testId={`${testId}-unlinked`}>
          <Rows>{data.unlinked.map((agent) => row(agent, agent.playground == null
            ? t("playgrounds.agents.startedFrom", { lead: agent.lead.label })
            : t("playgrounds.agents.startedFromIn", { lead: agent.lead.label, playground: agent.playground.name }), linkButton(agent)))}</Rows>
        </Group>
      )}
    </Box>
  );
}

const NONE: readonly SubagentCaller[] = [];

const rowId = (testId: string, agent: OpenAgent) => `${testId}-row-${agent.session}-${agent.id}`;

/** Every subagent's own words by its id: what a row says of the one that started it. */
const namesOf = (data: Read) =>
  new Map([...data.callers.flatMap((c) => c.batches.flatMap((b) => b.agents)), ...data.unlinked].filter((a) => a.description !== "").map((a) => [a.id, a.description]));

const callerHead = (caller: SubagentCaller, t: ReturnType<typeof useTranslation>["t"]) =>
  caller.kind === "chat"
    ? { title: t("playgrounds.agents.chat", { n: caller.number }), chip: t("playgrounds.agents.chatChip") }
    : { title: caller.label || t("playgrounds.agents.lead"), chip: t("playgrounds.agents.leadChip") };

/** Its subagents': "3 subagents: 24.8M tokens · $5.70 added to the total", or "of the chat's $7.60": the chat's cost has
 * them in it already. */
function CallerCost({ caller, testId }: { caller: SubagentCaller; testId: string }) {
  const { t } = useTranslation();
  const { usd, known } = useCost();
  const whole = caller.chat_cost_usd;
  const where = caller.kind === "lead" ? t("playgrounds.agents.added")
    // While its turn runs, the chat's cost is still the one its last turn ended with.
    : whole !== null && whole >= (caller.cost_usd ?? 0) ? t("playgrounds.agents.ofChat", { cost: usd(whole) }) : t("playgrounds.agents.inChat");
  return (
    <span data-testid={testId}>
      {t("playgrounds.agents.count", { count: caller.agents })}{": "}
      <TokensUsed tokens={caller.tokens} unknown={caller.tokens_unknown} testId={`${testId}-tokens`} />{" · "}
      {caller.cost_usd === null ? t("playgrounds.agents.costUnknown") : <><Box component="strong" sx={{ color: "text.primary" }}>{known(caller.cost_usd, caller.unknown)}</Box> {where}</>}
    </span>
  );
}

type GroupProps = {
  title: string;
  chip?: string;
  /** How many of its subagents work now. */
  working?: number;
  side: ReactNode;
  under?: ReactNode;
  /** With `onToggle`, its header opens and closes it: closed, the header is all there is. */
  expanded?: boolean;
  onToggle?: () => void;
  headingLevel: "h3" | "h4";
  children: ReactNode;
  testId: string;
};

function Group({ title, chip, working = 0, side, under, expanded = true, onToggle, headingLevel, children, testId }: GroupProps) {
  const { t } = useTranslation();
  return (
    <Paper component="section" variant="outlined" aria-labelledby={`${testId}-title`} sx={{ borderRadius: 2, overflow: "hidden", minWidth: 0 }} data-testid={testId}>
      {/* The whole header is the pointer's; the keyboard's and the screen reader's is the chevron, which says the state. */}
      <Box
        onClick={onToggle}
        sx={{ display: "flex", alignItems: "flex-start", columnGap: 0.75, px: 2, py: 1.25, bgcolor: "background.sunken", ...(expanded && { borderBottom: 1, borderColor: "divider" }), ...(onToggle !== undefined && { cursor: "pointer", paddingInlineStart: 1, "&:hover": { bgcolor: "action.hover" } }) }}
        data-testid={`${testId}-header`}
      >
        {onToggle !== undefined && <ExpandToggle expanded={expanded} onToggle={onToggle} label={t("playgrounds.agents.openBlock", { name: title })} controls={expanded ? `${testId}-rows` : undefined} testId={`${testId}-toggle`} />}
        <Box sx={{ flex: "1 1 0", minWidth: 0, display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1.25, rowGap: 0.25 }}>
          <Typography variant="subtitle2" component={headingLevel} id={`${testId}-title`} dir="auto" sx={{ overflowWrap: "anywhere" }}>{title}</Typography>
          {chip !== undefined && <Chip size="small" variant="outlined" label={chip} />}
          {working > 0 && <StateBadge state="running" label={t("playgrounds.agents.working", { count: working })} testId={`${testId}-working`} />}
          <Typography variant="body2" component="div" sx={{ flex: "1 1 100%", color: "text.secondary", [WIDE]: { flex: "0 1 auto", marginInlineStart: "auto" } }}>{side}</Typography>
          {under !== undefined && <Box sx={{ flex: "1 1 100%", display: "flex" }}>{under}</Box>}
        </Box>
      </Box>
      {expanded && <Box id={`${testId}-rows`}>{children}</Box>}
    </Paper>
  );
}

/** The message that led to a batch: when, and its words, cut to a line. */
function BatchLine({ batch, id }: { batch: SubagentBatch; id: string }) {
  const { t, i18n } = useTranslation();
  const when = batch.at === null ? null : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(batch.at));
  const words = batch.text !== "" ? null : t(batch.run === null ? "playgrounds.agents.unknownAsk" : "playgrounds.agents.onlyPictures");
  return (
    <Typography
      id={id}
      tabIndex={-1}
      variant="body2"
      component="p"
      sx={{ m: 0, px: 2, pt: 1.5, pb: 0.25, display: "flex", columnGap: 0.75, minWidth: 0, color: "text.secondary", "&:focus": { outline: "none", bgcolor: "action.hover" } }}
      data-testid={id}
    >
      {when !== null && <Box component="span" sx={{ flex: "none" }}>{when} ·</Box>}
      {words !== null ? <span>{words}</span> : (
        <Box component="q" dir="auto" title={batch.text} sx={{ color: "text.primary", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{batch.text}</Box>
      )}
    </Typography>
  );
}

function Rows({ children }: { children: ReactNode }) {
  return <Box component="ul" sx={{ listStyle: "none", m: 0, p: 0, "& > li + li": { borderTop: 1, borderColor: "divider" } }}>{children}</Box>;
}

/** Wide enough for the figures beside the name, by the list's own width: a column's, a narrow window's. */
const WIDE = "@container (min-width: 620px)";

/** A subagent's row: pressed, it opens. Its figures stand in two lines of columns beside its name, or under it where there
 * is no room: what it ran on, how long, its cost and state; then its context and its tokens. */
function AgentRow({ agent, under, action, levels, onOpen, listId }: { agent: Subagent | UnlinkedSubagent; under: string | null; action?: ReactNode; levels: ContextLevels; onOpen: () => void; listId: string }) {
  const name = useAgentName();
  const id = rowId(listId, agent);
  const testId = `${listId}-row-${agent.id}`;
  const { t } = useTranslation();
  const now = agentNow(agent, t);
  return (
    <Box component="li" sx={{ display: "flex", alignItems: "center", minWidth: 0 }}>
      {/* The whole row is the pointer's; the keyboard's is the name, a button of its own: the tokens are another. */}
      <Box
        onClick={onOpen}
        sx={{
          position: "relative", flex: "1 1 0", minWidth: 0, px: 2, py: 1.25, cursor: "pointer",
          display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1.5, rowGap: 0.25,
          "&:hover": { bgcolor: "action.hover" },
          [WIDE]: { display: "grid", alignItems: "start", gridTemplateColumns: action === undefined ? "minmax(0, 1fr) 6.75rem 4rem 3.75rem 7rem" : "minmax(0, 1fr) 10.5rem 4rem 3.75rem", gridTemplateRows: "auto 1fr" },
        }}
        data-testid={testId}
        data-state={agent.state}
      >
        <Box sx={{ flex: "1 1 100%", minWidth: 0, [WIDE]: { gridRow: "1 / span 2" } }}>
          <ButtonBase
            id={id}
            disableRipple
            aria-describedby={[now !== null && `${id}-now`, under !== null && `${id}-under`, `${id}-figures`].filter(Boolean).join(" ")}
            sx={(theme) => ({
              position: "static", display: "block", maxWidth: "100%", textAlign: "start", font: "inherit",
              // The ring is around the row, what a press opens.
              "&&.Mui-focusVisible": { outline: "none" },
              "&.Mui-focusVisible::after": { content: '""', position: "absolute", inset: 0, pointerEvents: "none", ...theme.mixins.focusRing, outlineOffset: -2 },
            })}
            data-testid={`${testId}-open`}
          >
            {/* `bdi`: each reads in its own letters' direction, and stands at the page's start with the others. */}
            <Typography component="span" variant="body1" sx={{ display: "block", overflowWrap: "anywhere" }}><bdi>{name(agent)}</bdi></Typography>
          </ButtonBase>
          {now !== null && (
            <Typography id={`${id}-now`} component="span" variant="caption" title={now.text} sx={{ display: "block", color: now.bad ? "error.main" : "text.secondary", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} data-testid={`${testId}-now`}><bdi>{now.text}</bdi></Typography>
          )}
          {under !== null && <Typography id={`${id}-under`} component="span" variant="caption" sx={{ display: "block", color: "text.secondary" }} data-testid={`${testId}-under`}>{under}</Typography>}
        </Box>
        <Box id={`${id}-figures`} sx={{ display: "contents" }}>
          <Figure><AgentModel agent={agent} testId={`${testId}-model`} /></Figure>
          <Figure><Box component="span" sx={{ color: "text.secondary" }}><AgentTime agent={agent} testId={`${testId}-time`} /></Box></Figure>
          <Figure><AgentCost agent={agent} testId={`${testId}-cost`} /></Figure>
          {action === undefined && <Figure><AgentState agent={agent} testId={`${testId}-state`} /></Figure>}
          <Box sx={{ flex: "1 1 100%", display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1.5, typography: "caption", color: "text.secondary", [WIDE]: { gridColumn: "2 / -1", justifyContent: "flex-end", flexWrap: "nowrap" } }}>
            <AgentContext agent={agent} levels={levels} testId={`${testId}-context`} />
            <Box component="span" sx={{ display: "inline-flex", [WIDE]: { minWidth: "5.75rem", justifyContent: "flex-end" } }}><TokensUsed tokens={agent.tokens} testId={`${testId}-tokens`} /></Box>
          </Box>
        </Box>
      </Box>
      {action !== undefined && action !== null && <Box sx={{ flex: "none", paddingInlineEnd: 2 }}>{action}</Box>}
    </Box>
  );
}

function Figure({ children }: { children: ReactNode }) {
  return <Box component="span" sx={{ display: "inline-flex", minHeight: 24, alignItems: "center", [WIDE]: { justifyContent: "flex-end" } }}>{children}</Box>;
}
