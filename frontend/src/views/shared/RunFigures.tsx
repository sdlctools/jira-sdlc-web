import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import type { ContextLevels, RunActivity } from "../../api/setup";
import { visuallyHidden } from "../../design-system/components/a11y";
import { MeterChip } from "../../design-system/components/charts";
import { DurationText } from "../../design-system/components/feedback";
import { compactNumber } from "../../lib/workspace/format";
import { liveContext } from "./runNumbers";

/** A dash for what the profilers couldn't measure: titled "not measured", and read so; never 0. */
export function Unmeasured() {
  const { t } = useTranslation();
  return (
    <Box component="span" title={t("runNumbers.notMeasured")}>
      <span aria-hidden="true">—</span>
      <Box component="span" sx={visuallyHidden}>{t("runNumbers.notMeasured")}</Box>
    </Box>
  );
}

/**
 * **A live run's context**, the one way it is shown (the run's block, Active's column): "637K / 1M" and a bar, amber from
 * the warning, red from the high mark, the exact numbers and the share in its tooltip; "window unknown" without a window,
 * the unmeasured dash without a request. `caption`: its name before it, where no column's header says it.
 */
export function RunContext({ activity, levels, caption, testId }: { activity: RunActivity | null; levels: ContextLevels; caption?: string; testId: string }) {
  const { t, i18n } = useTranslation();
  const context = liveContext(activity);
  if (context === null) return <Unmeasured />;
  const tokens = (n: number) => compactNumber(n, i18n.language);
  const grouped = (n: number) => new Intl.NumberFormat(i18n.language).format(n);
  return (
    <MeterChip
      value={context.context}
      max={context.window}
      label={t("runNumbers.context")}
      caption={caption}
      text={context.window === null
        ? `${tokens(context.context)} · ${t("runNumbers.windowUnknown")}`
        : t("runNumbers.contextOf", { context: tokens(context.context), window: tokens(context.window) })}
      description={context.window === null
        ? t("runNumbers.windowUnknownHelp", { context: grouped(context.context) })
        : t("runNumbers.contextExact", {
          context: grouped(context.context), window: grouped(context.window), share: Math.round((context.share ?? 0) * 100),
          warn: levels.warn, high: levels.high,
        })}
      warnAt={levels.warn / 100}
      highAt={levels.high / 100}
      testId={testId}
    />
  );
}

/** **How long a live run has been going**, the one way it is shown: since it started (never its time in the queue),
 * counting on by itself each second; the unmeasured dash when its start isn't known. */
export function RunElapsed({ started, testId }: { started: string | null; testId: string }) {
  return started === null ? <Unmeasured /> : <DurationText start={new Date(started).getTime()} end={null} testId={testId} />;
}
