import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import FastForwardRoundedIcon from "@mui/icons-material/FastForwardRounded";

import type { RunActivity, SetupRun } from "../../api/setup";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { compactNumber } from "../../lib/workspace/format";
import { useNow } from "../shared/useNow";
import { mayStillRun } from "./goOn";
import { RoomNote } from "./RunContextLimit";
import { useLongAgo } from "./useLongAgo";
import { limitLabel, overTime, QUIET_TICK_MS, quietMinutes, scheduledFor } from "./runActivityState";

function useFormats() {
  const { t, i18n } = useTranslation();
  return {
    t,
    time: (v: string) => new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(v)),
    when: (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)),
    tokens: (n: number) => compactNumber(n, i18n.language),
    percent: (share: number) => Math.round(share * 100),
    usd: (n: number) => new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(n),
  };
}

/** What the line reads of a run: a panel's `SetupRun`, or a timeline's run (JSW-48). */
export type ActivityRun = Pick<SetupRun, "status" | "activity" | "last_line_at" | "waiting" | "started" | "quiet_after_min" | "time_limit_min" | "notice_at" | "over_time">;

/**
 * **What a live run is doing** (JSW-47): its stream's last line's time, its last tool call (name and description),
 * turns, context (out of its limit, and its share; "window unknown" without one) and cost so far, as
 * `run.activity` keeps them live; and, beside them, "Waiting on you" (a card is
 * pending) or "Quiet for N min" (no line for the threshold: a hung run shows without reading files), and, past its
 * kind's minutes, that it is: a notice, nothing stops it. Unmeasured shows as unknown, never 0. Nothing while the run isn't running.
 */
export function RunActivityLine({ run, testId }: { run: ActivityRun; testId: string }) {
  const { t, time, tokens, usd, percent } = useFormats();
  const now = useNow(QUIET_TICK_MS);
  if (run.status !== "running") return null;
  const contextText = (a: RunActivity) => {
    if (a.context === null) return t("setup.runs.activity.contextUnknown");
    const max = a.limit ?? a.window ?? null;
    if (max === null) return a.window === undefined ? t("setup.runs.activity.context", { tokens: tokens(a.context) }) : t("setup.runs.activity.contextNoWindow", { tokens: tokens(a.context) });
    return t("setup.runs.activity.contextOf", { tokens: tokens(a.context), max: tokens(max), share: percent(a.context / max) });
  };
  const activity = run.activity && "turns" in run.activity ? (run.activity as RunActivity) : null;
  const at = run.last_line_at ?? activity?.at ?? null;
  const quiet = quietMinutes(run, now);
  const over = overTime(run, now);
  const parts = [
    at === null ? t("setup.runs.activity.noLine") : t("setup.runs.activity.lastLine", { when: time(at) }),
    ...(activity === null ? [] : [
      ...(activity.tool !== "" ? [activity.tool] : []),
      t("setup.runs.activity.turns", { count: activity.turns }),
      contextText(activity),
      activity.cost_usd === null ? t("setup.runs.activity.costUnknown") : t("setup.runs.activity.cost", { cost: usd(activity.cost_usd) }),
    ]),
  ];
  return (
    <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={testId}>
      {run.waiting > 0 ? (
        <StateBadge state="waiting" label={t("setup.runs.activity.waiting")} size="small" testId={`${testId}-waiting`} />
      ) : quiet !== null ? (
        <Box component="span" title={t("setup.runs.activity.quietHelp", { min: quiet })}>
          <StateBadge state="waiting" label={t("setup.runs.activity.quiet", { min: quiet })} size="small" testId={`${testId}-quiet`} />
        </Box>
      ) : null}
      {over !== null && (
        <Box component="span" title={t("runNumbers.overTimeHelp", { min: over.limit_min, worked: over.worked_min })}>
          <StateBadge state="waiting" label={t("runNumbers.overTime", { min: over.limit_min })} size="small" testId={`${testId}-over-time`} />
        </Box>
      )}
      <Typography variant="caption" dir="auto" sx={{ color: "text.secondary" }} data-testid={`${testId}-text`}>
        {parts.join(" · ")}
      </Typography>
    </Stack>
  );
}

/**
 * **A run's notices** while it works: that it has worked longer than its kind's minutes, how long, and what it is doing or
 * waits for (time never stops it: letting it go on needs nothing); and that it reached its context limit and is stopping.
 */
export function RunNotices({ run, testId }: { run: ActivityRun & Pick<SetupRun, "context_stop">; testId: string }) {
  const { t, tokens } = useFormats();
  const now = useNow(QUIET_TICK_MS);
  if (run.status !== "running") return null;
  const over = overTime(run, now);
  const quiet = quietMinutes(run, now);
  const tool = run.activity && "tool" in run.activity ? run.activity.tool : "";
  const stop = run.context_stop ?? null;
  return (
    <>
      {over !== null && (
        <InlineAlert severity="info" title={t("setup.runs.overTime.title", { min: over.limit_min })} testId={`${testId}-over-time`}>
          {t("setup.runs.overTime.body", { worked: over.worked_min })}{" "}
          {run.waiting > 0 ? t("setup.runs.overTime.waiting") : quiet !== null ? t("setup.runs.overTime.quiet", { min: quiet })
            : tool !== "" ? <>{t("setup.runs.overTime.doing")} <bdi>{tool}</bdi></> : null}
        </InlineAlert>
      )}
      {stop !== null && stop.limit !== null && (
        <InlineAlert severity="info" title={t("setup.runs.contextLimit.stoppingTitle")} testId={`${testId}-context-limit`}>
          {t("setup.runs.contextLimit.stopping", { limit: tokens(stop.limit) })}
        </InlineAlert>
      )}
    </>
  );
}

type LimitProps = {
  run: SetupRun;
  /** Resume is offered (the run is its step's latest, the panel acts on it). */
  canResume: boolean;
  disabled: boolean;
  /** `now`: Resume now (JSW-65), else after the reset. */
  onResume: (now: boolean) => void;
  testId: string;
};

/**
 * **A run stopped on the usage limit** (JSW-47): never shown as a crash. It says which window stopped it and when it
 * resets, and offers "Resume after the reset" (a revision of the same session with a standard note, queued not before
 * the reset; "Resume now" once it has passed). Before the reset "Resume now" stands beside it too (JSW-65): the user's
 * word that the window is open (another plan, say), so the resume and every run waiting for the window go now.
 */
export function RunLimitNotice({ run, canResume, disabled, onResume, testId }: LimitProps) {
  const { t, when } = useFormats();
  const now = useNow(QUIET_TICK_MS);
  const [press, longAgo] = useLongAgo(run, testId);
  if (run.outcome !== "limit_stopped") return null;
  const resets = run.limit?.resets_at ?? null;
  const passed = resets === null || new Date(resets).getTime() <= now;
  const windowKey = run.limit?.window === "five_hour" || run.limit?.window === "seven_day" ? run.limit.window : "unknown";
  const windowName = t(`setup.runs.limit.window.${windowKey}`);
  return (
    <InlineAlert
      severity="warning"
      title={limitLabel(run, when, t)}
      testId={testId}
      action={canResume ? (
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
          <Box component="span" title={t("setup.runs.limit.resumeHelp")}>
            <Button size="small" color="inherit" startIcon={<PlayArrowRoundedIcon />} onClick={() => press(() => onResume(false))} disabled={disabled} sx={{ textAlign: "start" }} data-testid={`${testId}-resume`}>
              {passed ? t("setup.runs.limit.resumeNow") : t("setup.runs.limit.resume")}
            </Button>
          </Box>
          {!passed && <ResumeNowButton disabled={disabled} onClick={() => press(() => onResume(true))} testId={`${testId}-resume-now`} />}
        </Stack>
      ) : undefined}
    >
      {passed && resets !== null
        ? t("setup.runs.limit.bodyReset", { window: windowName, when: when(resets) })
        : t("setup.runs.limit.body", { window: windowName })}
      {mayStillRun(run, now) && <Box sx={{ mt: 0.5 }} data-testid={`${testId}-background`}>{t("setup.runs.goOn.background")}</Box>}
      {longAgo}
      {canResume && <Box sx={{ mt: 1, "&:empty": { display: "none" } }}><RoomNote room={run.room} testId={`${testId}-room`} /></Box>}
    </InlineAlert>
  );
}

/** "Resume now" (JSW-65): the user's word that the usage window is open; its help says what else goes with it. */
export function ResumeNowButton({ disabled, onClick, testId }: { disabled: boolean; onClick: () => void; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box component="span" title={t("setup.runs.limit.resumeNowHelp")}>
      <Button size="small" color="inherit" startIcon={<FastForwardRoundedIcon />} onClick={onClick} disabled={disabled} sx={{ whiteSpace: "nowrap" }} data-testid={testId}>
        {t("setup.runs.limit.resumeNow")}
      </Button>
    </Box>
  );
}

type ScheduledProps = {
  run: SetupRun;
  /** Resume now on a held resume (JSW-65): offered when given. */
  onResumeNow?: () => void;
  disabled?: boolean;
  testId: string;
};

/**
 * A queued resume waiting for the reset (JSW-47): when it starts. Cancel (the panel's) keeps it from starting; "Resume
 * now" (JSW-65) releases it at once, as the user's word that the window is open.
 */
export function RunScheduled({ run, onResumeNow, disabled = false, testId }: ScheduledProps) {
  const { t, when } = useFormats();
  const now = useNow(QUIET_TICK_MS);
  const at = scheduledFor(run, now);
  if (at === null && !run.limit_resume) return null;
  const held = at !== null && run.limit_resume && run.revises !== null && onResumeNow !== undefined;
  return (
    <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={testId}>
        {at !== null ? t("setup.runs.limit.scheduled", { when: when(at) }) : t("setup.runs.limit.resumes")}
      </Typography>
      {held && <ResumeNowButton disabled={disabled} onClick={onResumeNow} testId={`${testId}-resume-now`} />}
    </Stack>
  );
}
