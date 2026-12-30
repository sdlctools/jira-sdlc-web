import { type KeyboardEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import FastForwardRoundedIcon from "@mui/icons-material/FastForwardRounded";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import RestartAltRoundedIcon from "@mui/icons-material/RestartAltRounded";

import type { SetupRun } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { useNow } from "../shared/useNow";
import { mayStillRun } from "./goOn";
import { RoomNote } from "./RunContextLimit";
import { QUIET_TICK_MS } from "./runActivityState";
import { useLongAgo } from "./useLongAgo";

type Props = {
  run: SetupRun;
  /** Why it stopped, in the skill's words; absent: who stopped it, and what goes on. */
  why?: ReactNode;
  /** The panel acts on the run: without it, only why it stopped. */
  acts: boolean;
  /** No action can be pressed now (signed out, an instance's copy, one under way). */
  off: boolean;
  /** Why the worktree takes no run now, said on the disabled buttons ("" = it takes one). */
  blocked?: string;
  /** What is written in Continue's field (`useGoOnDraft`). */
  message: string;
  onMessage: (message: string) => void;
  onContinue: (message: string) => void;
  /** An earlier run that stopped on the usage limit goes on: after its reset, or `now`. */
  onResume: (now: boolean) => void;
  /** A new run instead, the quiet choice beside it: Start over, Start fresh; absent where the panel has its own button. */
  over?: { label: string; onClick: () => void };
  testId: string;
};

/**
 * **A run that stopped short of its end, and its one way on** (backlog 935, JSW-177), in one box: what happened, then
 * **Continue**: the same session goes on from where it stopped, told how it stopped and what is written here, which may be
 * nothing. A new run is the quiet choice beside it. When its conversation can't go on, the box says why, in the server's words.
 */
export default function RunStopped({ run, why, acts, off, blocked = "", message, onMessage, onContinue, onResume, over, testId }: Props) {
  const { t } = useTranslation();
  const now = useNow(QUIET_TICK_MS);
  const [press, longAgo] = useLongAgo(run, testId);
  const way = run.go_on;
  const held = off || blocked !== "";
  const noRoom = run.room?.state === "none";  // at its context limit, no round starts in its session: the note below says so
  const goes = way !== null && way.how !== "start" && way.refused === "" && !noRoom;
  const cant = way === null || noRoom ? "" : way.refused !== "" ? way.refused : way.how === "start" ? t("setup.runs.goOn.noSession") : "";
  const send = () => {
    if (!held) press(() => onContinue(message.trim()));
  };
  // As in a dialog's form: Ctrl / ⌘ + Enter sends from the field, where a plain Enter is a new line.
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send();
  };
  const overButton = over === undefined ? null
    : <StartOverButton label={over.label} off={off} blocked={blocked} onClick={over.onClick} testId={`${testId}-start-over`} />;
  return (
    <InlineAlert severity="warning" testId={testId}>
      {longAgo}
      {why ?? <StoppedWhy run={run} testId={`${testId}-why`} />}
      {way !== null && way.from === run.id && run.status !== "done" && mayStillRun(run, now) && (
        <Box sx={{ mt: 0.5 }} data-testid={`${testId}-background`}>{t("setup.runs.goOn.background")}</Box>
      )}
      {acts && way !== null && way.how !== "start" && <Box sx={{ mt: 1, "&:empty": { display: "none" } }}><RoomNote room={run.room} testId={`${testId}-room`} /></Box>}
      {acts && goes && way.how === "resume" && (
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", mt: 1.5 }}>
          <Box component="span" title={blocked || t("setup.runs.limit.resumeHelp")}>
            <Button size="small" variant="contained" startIcon={<PlayArrowRoundedIcon />} onClick={() => press(() => onResume(false))} disabled={held} data-testid={`${testId}-resume`}>
              {t("setup.runs.limit.resume")}
            </Button>
          </Box>
          <Box component="span" title={blocked || t("setup.runs.limit.resumeNowHelp")}>
            <Button size="small" color="inherit" startIcon={<FastForwardRoundedIcon />} onClick={() => press(() => onResume(true))} disabled={held} data-testid={`${testId}-resume-now`}>
              {t("setup.runs.limit.resumeNow")}
            </Button>
          </Box>
          {overButton}
        </Stack>
      )}
      {acts && goes && way.how !== "resume" && (
        <Box component="form" noValidate onSubmit={(event) => { event.preventDefault(); send(); }} onKeyDown={onKeyDown} sx={{ mt: 2 }} data-testid={`${testId}-form`}>
          <TextInputField
            label={t("setup.runs.goOn.message")}
            placeholder={t("setup.runs.goOn.example")}
            helperText={t("setup.runs.goOn.help")}
            value={message}
            onChange={onMessage}
            multiline
            dir="auto"
            disabled={off}
            testId={`${testId}-message`}
          />
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", mt: 1.5 }}>
            <Box component="span" title={blocked || undefined}>
              <Button type="submit" size="small" variant="contained" startIcon={<PlayArrowRoundedIcon />} disabled={held} data-testid={`${testId}-continue`}>
                {t("setup.runs.goOn.button")}
              </Button>
            </Box>
            {overButton}
          </Stack>
        </Box>
      )}
      {acts && !goes && (
        <>
          {cant !== "" && <Typography variant="body2" dir="auto" sx={{ mt: 1 }} data-testid={`${testId}-cant`}>{cant}</Typography>}
          {overButton !== null && <Box sx={{ mt: 1 }}>{overButton}</Box>}
        </>
      )}
    </InlineAlert>
  );
}

/** What happened to a run that stopped short, as far as no other notice on its panel says it: who stopped it, that its
 * context limit was raised since, that it is an earlier run which goes on; else that its conversation is kept. */
function StoppedWhy({ run, testId }: { run: SetupRun; testId: string }) {
  const { t } = useTranslation();
  const way = run.go_on;
  const passedOver = way !== null && way.from !== null && way.from !== run.id;
  const said = [
    ...(run.status !== "cancelled" ? [] : [(run.cancelled_by ?? "") !== "" ? t("setup.runs.goOn.stoppedBy", { name: run.cancelled_by }) : t("setup.runs.goOn.stopped")]),
    ...(run.outcome === "context_limit" ? [t("setup.runs.goOn.limitRaised")] : []),
    ...(passedOver ? [t("setup.runs.goOn.passedOver", { id: way.from })] : []),
  ];
  if (said.length === 0 && way !== null && way.how !== "start") said.push(t("setup.runs.goOn.kept"));
  return <Box data-testid={testId}>{said.join(" ")}</Box>;
}

/** A new run from the top: the quiet choice beside Continue, or beside a usage limit's own resume. */
export function StartOverButton({ label, off, blocked, onClick, testId }: { label?: string; off: boolean; blocked: string; onClick: () => void; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box component="span" title={blocked || undefined}>
      <Button size="small" color="inherit" startIcon={<RestartAltRoundedIcon />} onClick={onClick} disabled={off || blocked !== ""} data-testid={testId}>
        {label ?? t("setup.runs.goOn.startOver")}
      </Button>
    </Box>
  );
}
