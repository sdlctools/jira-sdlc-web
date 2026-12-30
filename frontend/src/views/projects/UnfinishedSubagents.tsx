import { Fragment, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";

import { refusalText } from "../../api/client";
import type { SetupRun, UnfinishedSubagent } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { RoomNote } from "./RunContextLimit";
import { useAgentName } from "./subagentText";

/** How many are named of each state; the Subagents tab lists every one. */
const NAMED = 6;
const STATES = ["limit", "failed", "lost", "stopped"] as const;

type Props = {
  run: Pick<SetupRun, "outcome" | "unfinished_subagents" | "room">;
  /** It is a chat's: the note about its room says so. */
  chat?: boolean;
  /** Its session can be sent a message from here: absent where the run is only read. A promise that fails is refused, and
   * the reason shown here. */
  onAsk?: () => Promise<unknown>;
  /** It can't be sent one now (signed out, a turn under way), and why, when there is more to say than the page does. */
  disabled?: boolean;
  why?: string;
  /** The run's own resume, offered beside this, asks for the same: no second button. */
  resumes?: boolean;
  testId: string;
};

/**
 * **The subagents a run went on without**: those that stopped or failed in it and never finished since, by name
 * (`core/run_subagents.py`), on a turn's card and at a run's end, so nobody has to open the Subagents tab to know. For those
 * the usage limit stopped, one press sends the session a message that asks it to resume them. Nothing when all finished.
 */
export default function UnfinishedSubagents({ run, chat = false, onAsk, disabled = false, why = "", resumes = false, testId }: Props) {
  const { t } = useTranslation();
  const name = useAgentName();
  const [asking, setAsking] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const all = run.unfinished_subagents ?? [];
  if (all.length === 0) return null;
  const groups = STATES.map((state) => ({ state, agents: all.filter((a) => a.state === state) })).filter((g) => g.agents.length > 0);
  const limited = groups[0].state === "limit" ? groups[0].agents.length : 0;
  const ask = () => {
    setAsking(true);
    setRefused(null);
    void onAsk?.().catch((cause: unknown) => setRefused(refusalText(cause))).finally(() => setAsking(false));
  };
  return (
    <InlineAlert
      // One that somebody stopped on purpose is worth knowing, not a warning.
      severity={groups.every((g) => g.state === "stopped") ? "info" : "warning"}
      testId={testId}
      action={onAsk !== undefined && limited > 0 && !resumes ? (
        <Box component="span" title={why || t("playgrounds.agents.unfinished.askHelp")} sx={{ display: "inline-flex" }}>
          <Button size="small" color="inherit" startIcon={<PlayArrowRoundedIcon />} onClick={ask} disabled={disabled || asking || run.room?.state === "none"} sx={{ textAlign: "start" }} data-testid={`${testId}-ask`}>
            {t("playgrounds.agents.unfinished.ask", { count: limited })}
          </Button>
        </Box>
      ) : undefined}
    >
      {groups.map(({ state, agents }) => (
        <Box key={state} sx={{ overflowWrap: "anywhere" }} data-testid={`${testId}-${state}`}>
          {t(`playgrounds.agents.unfinished.${state}`, { count: agents.length })}{" "}
          <Names agents={agents} name={name} />
        </Box>
      ))}
      {resumes && limited > 0 && <Box data-testid={`${testId}-resumes`}>{t("playgrounds.agents.unfinished.resumes", { count: limited })}</Box>}
      {/* Little room is left: said beside the button, which then goes on all the same (backlog 1148). */}
      {onAsk !== undefined && limited > 0 && !resumes && <Box sx={{ mt: 1, "&:empty": { display: "none" } }}><RoomNote room={run.room} chat={chat} testId={`${testId}-room`} /></Box>}
      {refused !== null && <Box role="status" sx={{ mt: 0.5, fontWeight: 600 }} data-testid={`${testId}-refused`}>{t("setup.runs.refused")}: <bdi>{refused}</bdi></Box>}
    </InlineAlert>
  );
}

function Names({ agents, name }: { agents: UnfinishedSubagent[]; name: (agent: UnfinishedSubagent) => string }) {
  const { t } = useTranslation();
  const more = agents.length - NAMED;
  return (
    <>
      {agents.slice(0, NAMED).map((agent, i) => <Fragment key={agent.id}>{i > 0 && ", "}“<bdi>{name(agent)}</bdi>”</Fragment>)}
      {more > 0 && <>{", "}{t("playgrounds.agents.unfinished.more", { count: more })}</>}
    </>
  );
}
