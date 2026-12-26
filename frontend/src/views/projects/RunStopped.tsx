import { type KeyboardEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import RestartAltRoundedIcon from "@mui/icons-material/RestartAltRounded";

import type { SetupRun } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { RoomNote } from "./RunContextLimit";

/** What Continue sends when nothing is written: claude reads it, so it is the same words in every language. */
export const GO_ON = "Fixed, go on";

/** What is written to go on with run `run`, not sent yet: the screen keeps it while the panel is off it (another tab
 * open), and it is that run's only, so a newer run starts with none. */
export type GoOnDraft = { run: number; text: string };

type Props = {
  run: SetupRun;
  /** Why it stopped, in the skill's words. */
  why: ReactNode;
  /** The panel acts on the run: without it, only why it stopped. */
  acts: boolean;
  /** No action can be pressed now (signed out, an instance's copy, one under way). */
  off: boolean;
  /** Why the worktree takes no run now, said on the disabled buttons ("" = it takes one). */
  blocked: string;
  /** What is written in Continue's field, kept by the screen (`GoOnDraft`). */
  message: string;
  onMessage: (message: string) => void;
  onContinue: (message: string) => void;
  onStartOver: () => void;
  testId: string;
};

/**
 * **A run that stopped short of its end, and the ways on** (backlog 935), in one box: why it stopped, then
 * **Continue**, the main way: the same session goes on from where it stopped, told what was changed meanwhile
 * (`GO_ON` when nothing is written). **Start over** is the quiet one, behind its confirmation. A run with no session
 * to go on with says why, and offers Start over alone.
 */
export default function RunStopped({ run, why, acts, off, blocked, message, onMessage, onContinue, onStartOver, testId }: Props) {
  const { t } = useTranslation();
  const held = off || blocked !== "";
  const goes = run.revisable && run.room?.state !== "none";  // at its context limit, no round starts in its session
  const send = () => {
    if (!held) onContinue(message.trim() || GO_ON);
  };
  // As in a dialog's form: Ctrl / ⌘ + Enter sends from the field, where a plain Enter is a new line.
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== "Enter" || !(event.ctrlKey || event.metaKey) || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send();
  };
  const cant = run.reply_closed || t(run.status === "cancelled" ? "setup.runs.goOn.cancelled" : "setup.runs.goOn.noSession");
  return (
    <InlineAlert severity="warning" testId={testId}>
      {why}
      {acts && run.revisable && <Box sx={{ mt: 1, "&:empty": { display: "none" } }}><RoomNote room={run.room} testId={`${testId}-room`} /></Box>}
      {acts && goes && (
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
            <StartOverButton off={off} blocked={blocked} onClick={onStartOver} testId={`${testId}-start-over`} />
          </Stack>
        </Box>
      )}
      {acts && !goes && (
        <>
          {!run.revisable && <Typography variant="body2" dir="auto" sx={{ mt: 1 }} data-testid={`${testId}-cant`}>{cant}</Typography>}
          <Box sx={{ mt: 1 }}><StartOverButton off={off} blocked={blocked} onClick={onStartOver} testId={`${testId}-start-over`} /></Box>
        </>
      )}
    </InlineAlert>
  );
}

/** Start over: a new run from the top, the quiet choice beside Continue, or beside a usage limit's own resume. */
export function StartOverButton({ off, blocked, onClick, testId }: { off: boolean; blocked: string; onClick: () => void; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box component="span" title={blocked || undefined}>
      <Button size="small" color="inherit" startIcon={<RestartAltRoundedIcon />} onClick={onClick} disabled={off || blocked !== ""} data-testid={testId}>
        {t("setup.runs.goOn.startOver")}
      </Button>
    </Box>
  );
}
