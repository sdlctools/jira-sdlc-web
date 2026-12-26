import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import RestartAltRoundedIcon from "@mui/icons-material/RestartAltRounded";

import { getRun, type SessionRoom, type SetupRun } from "../../api/setup";
import { InlineAlert } from "../../design-system/components/feedback";
import { ClampedContent } from "../../design-system/components/lists";
import { MarkdownText } from "../../design-system/patterns/content";
import { compactNumber, fullNumber } from "../../lib/workspace/format";
import { useLoad } from "../shared/useLoad";

const REPORT_HEIGHT = 200;

/**
 * **A run that reached its context limit** (`core/context_limit.py`): never shown as a failure. It says that it stopped there
 * and shows its report (what it did, what is left; the last thing it said when it was ended before it reported), and offers
 * the next round as it is done by hand: a fresh run, with that report as its note.
 */
export function RunContextLimit({ run, onStartFresh, disabled = false, why = "", testId }: {
  run: SetupRun;
  /** Starts the next round, given the report; absent: nothing starts from here. */
  onStartFresh?: (report: string) => void;
  disabled?: boolean;
  /** Why no run can start now, on the button ("" = it can). */
  why?: string;
  testId: string;
}) {
  const { t, i18n } = useTranslation();
  const loaded = useLoad(() => getRun(run.id), `context-limit-report:${run.id}`);
  const report = loaded.data?.report ?? "";
  const early = run.context_stop?.by === "app";
  const size = run.context_stop?.context ?? null;
  return (
    <InlineAlert
      severity="warning"
      title={t("setup.runs.contextLimit.title")}
      testId={testId}
      action={onStartFresh === undefined ? undefined : (
        <Box component="span" title={why || undefined}>
          <Button size="small" color="inherit" startIcon={<RestartAltRoundedIcon />} disabled={disabled || why !== "" || loaded.loading}
            onClick={() => onStartFresh(report)} sx={{ textAlign: "start" }} data-testid={`${testId}-start-fresh`}>
            {t("setup.runs.contextLimit.startFresh")}
          </Button>
        </Box>
      )}
    >
      {t(early ? "setup.runs.contextLimit.byApp" : "setup.runs.contextLimit.byRun", { size: size === null ? "" : fullNumber(size, i18n.language) })}
      {report !== "" && (
        <Box sx={{ mt: 1.5 }}>
          <Typography variant="caption" component="p" sx={{ m: 0, mb: 0.5, fontWeight: 600 }}>{t(early ? "setup.runs.contextLimit.lastSaid" : "setup.runs.contextLimit.report")}</Typography>
          <ClampedContent collapsedHeight={REPORT_HEIGHT} moreLabel={t("playgrounds.chat.showMore")} lessLabel={t("playgrounds.chat.showLess")} testId={`${testId}-report-clamp`}>
            <MarkdownText markdown={report} headingOffset={4} dense testId={`${testId}-report`} />
          </ClampedContent>
        </Box>
      )}
    </InlineAlert>
  );
}

/** What another round in an ended run's session is told before it starts: little room is left, or none; nothing with enough. */
export function RoomNote({ room, chat = false, testId }: { room: SessionRoom | null | undefined; chat?: boolean; testId: string }) {
  const { t, i18n } = useTranslation();
  if (room == null || room.state === "enough" || room.limit === null) return null;
  const size = (n: number) => compactNumber(n, i18n.language);
  const of = { context: room.context === null ? "" : size(room.context), limit: size(room.limit), left: size(Math.max(0, room.limit - (room.context ?? room.limit))) };
  return (
    <InlineAlert severity={room.state === "none" ? "warning" : "info"} dense testId={testId}>
      {t(`setup.runs.room.${chat ? "chat" : "run"}.${room.state}`, of)}
    </InlineAlert>
  );
}
