import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";

import { visuallyHidden } from "../../design-system/components/a11y";
import { MeterChip } from "../../design-system/components/charts";
import { DurationText } from "../../design-system/components/feedback";
import { quietMinutes } from "../projects/runActivityState";
import { useNow } from "./useNow";
import { runTeamText } from "./teamText";
import { liveContext, profileText, secondsSince, tokensOf, toolName, type NumbersRun } from "./runNumbers";

/** How often a live row reads the clock again ("Read · 20 s ago"); the elapsed time ticks on its own. */
const LIVE_TICK_MS = 5_000;
const IDLE_TICK_MS = 60_000;
/** A live run this close to its deadline (minutes) shows its limit in amber (JSW-114). */
const LIMIT_WARN_MIN = 10;

/** A dash for what the profilers couldn't measure: titled "not measured", and read so; never 0. */
function Unmeasured() {
  const { t } = useTranslation();
  return (
    <Box component="span" title={t("runNumbers.notMeasured")}>
      <span aria-hidden="true">—</span>
      <Box component="span" sx={visuallyHidden}>{t("runNumbers.notMeasured")}</Box>
    </Box>
  );
}

/** One figure: its name, then its value, or the unmeasured dash. A value is numbers or a time (`dir="ltr"`), or `words`
 * with numbers in them, which take the page's direction (the numbers keep theirs). A time inherits the chip's size. */
function Figure({ name, value, title, color, words, testId }: { name: string; value: ReactNode | null; title?: string; color?: "warning"; words?: boolean; testId: string }) {
  return (
    <Chip
      size="small"
      variant="outlined"
      color={color ?? "default"}
      title={title}
      data-testid={testId}
      label={
        <>
          <Box component="span" sx={{ color: "text.secondary" }}>{name}</Box>{" "}
          {value === null ? <Unmeasured /> : (
            <Box component="span" dir={words ? undefined : "ltr"} sx={{ fontVariantNumeric: "tabular-nums", "& .MuiTypography-root": { fontSize: "inherit", lineHeight: "inherit" } }}>{value}</Box>
          )}
        </>
      }
    />
  );
}

/**
 * **A run's numbers on its collapsed row** (JSW-58): compact chips on one line that wrap. Live: its profile, the time
 * and its team (JSW-61), the time it has run (ticking), turns, a context meter out of its window (neutral, then amber from the warning, red from the
 * high mark; the exact numbers in its tooltip), the cost so far, its last activity ("Read · 20 s ago", quiet, or
 * waiting on you), its time limit and the time left to its deadline (JSW-114: paused while a card waits, amber near
 * the end) and its station. Ended: its outcome, how long it took, turns, tokens in and out with the cache's
 * share, its own cost (and a revision's session total), its PRs as links. Queued: its profile and a scheduled resume.
 * What wasn't measured is a dash titled "not measured", never 0.
 */
export default function RunNumbers({ run, testId }: { run: NumbersRun; testId: string }) {
  const { t, i18n } = useTranslation();
  const live = run.status === "running";
  const now = useNow(live ? LIVE_TICK_MS : IDLE_TICK_MS);
  const tokens = (n: number) => new Intl.NumberFormat(i18n.language, { notation: "compact", maximumFractionDigits: 1 }).format(n);
  const grouped = (n: number) => new Intl.NumberFormat(i18n.language).format(n);
  const usd = (n: number) => new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(n);
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const ago = (seconds: number) => {
    const rtf = new Intl.RelativeTimeFormat(i18n.language, { numeric: "always", style: "narrow" });
    if (seconds < 60) return rtf.format(-seconds, "second");
    if (seconds < 3600) return rtf.format(-Math.floor(seconds / 60), "minute");
    return rtf.format(-Math.floor(seconds / 3600), "hour");
  };
  const profile = profileText(run) || t("runNumbers.defaultModel");
  const figures: ReactNode[] = [
    <Figure key="profile" name={t("runNumbers.profile")} value={profile} testId={`${testId}-profile`} />,
  ];
  const team = runTeamText(run.team, t);
  if (team !== null) figures.push(<Figure key="team" name={t("runNumbers.team")} value={team} testId={`${testId}-team`} />);

  if (run.status === "queued") {
    if (run.not_before !== null && new Date(run.not_before).getTime() > now) {
      figures.push(<Chip key="scheduled" size="small" variant="outlined" label={t("runNumbers.scheduled", { when: when(run.not_before) })} data-testid={`${testId}-scheduled`} />);
    }
  } else if (live) {
    const activity = run.activity;
    const context = liveContext(activity);
    figures.push(
      <Figure key="elapsed" name={t("runNumbers.elapsed")} testId={`${testId}-elapsed`}
        value={run.started === null ? null : <DurationText start={new Date(run.started).getTime()} end={null} testId={`${testId}-elapsed-time`} />} />,
      <Figure key="turns" name={t("runNumbers.turns")} value={activity === null ? null : grouped(activity.turns)} testId={`${testId}-turns`} />,
    );
    if (run.timeLimitMin !== null) {
      // JSW-114: its limit and the time left to its deadline, which a card's wait moves later (paused meanwhile).
      const left = run.deadline === null ? null : Math.max(0, Math.floor((new Date(run.deadline).getTime() - now) / 60_000));
      const value = run.waiting > 0 ? t("runNumbers.limitPaused", { min: run.timeLimitMin })
        : left === null ? t("runNumbers.limitValue", { min: run.timeLimitMin })
          : t("runNumbers.limitLeft", { min: run.timeLimitMin, left });
      figures.push(
        <Figure key="limit" name={t("runNumbers.limit")} value={value} words color={left !== null && left <= LIMIT_WARN_MIN && run.waiting === 0 ? "warning" : undefined}
          title={run.deadline === null ? t("runNumbers.limitHelp") : t("runNumbers.limitEnds", { when: when(run.deadline) })} testId={`${testId}-limit`} />,
      );
    }
    if (context === null) {
      figures.push(<Figure key="context" name={t("runNumbers.context")} value={null} testId={`${testId}-context`} />);
    } else {
      const share = context.share;
      figures.push(
        <MeterChip
          key="context"
          value={context.context}
          max={context.window}
          label={t("runNumbers.context")}
          caption={t("runNumbers.context")}
          text={context.window === null
            ? `${tokens(context.context)} · ${t("runNumbers.windowUnknown")}`
            : t("runNumbers.contextOf", { context: tokens(context.context), window: tokens(context.window) })}
          description={context.window === null
            ? t("runNumbers.windowUnknownHelp", { context: grouped(context.context) })
            : t("runNumbers.contextExact", {
              context: grouped(context.context), window: grouped(context.window), share: Math.round((share ?? 0) * 100),
              warn: run.levels.warn, high: run.levels.high,
            })}
          warnAt={run.levels.warn / 100}
          highAt={run.levels.high / 100}
          testId={`${testId}-context`}
        />,
      );
    }
    figures.push(<Figure key="cost" name={t("runNumbers.cost")} value={activity?.cost_usd == null ? null : usd(activity.cost_usd)} testId={`${testId}-cost`} />);
    const quiet = quietMinutes({ ...run, quiet_after_min: run.quiet_after_min }, now);
    const at = run.last_line_at ?? activity?.at ?? null;
    const last = run.waiting > 0 ? t("runNumbers.waiting")
      : quiet !== null ? t("runNumbers.quiet", { min: quiet })
        : at === null ? t("runNumbers.noLine")
          : activity !== null && activity.tool !== "" ? t("runNumbers.lastTool", { tool: toolName(activity.tool), ago: ago(secondsSince(at, now)) })
            : ago(secondsSince(at, now));
    figures.push(
      <Chip key="last" size="small" variant="outlined" color={run.waiting > 0 || quiet !== null ? "warning" : "default"}
        label={<><Box component="span" sx={{ color: "text.secondary" }}>{t("runNumbers.lastActivity")}</Box>{" "}<span dir="auto">{last}</span></>}
        title={activity?.tool || undefined} data-testid={`${testId}-last`} />,
    );
    if (run.station !== null) figures.push(<Figure key="station" name={t("runNumbers.station")} value={run.station} testId={`${testId}-station`} />);
  } else {
    if (run.outcome !== "" && run.outcome !== "limit_stopped") {
      figures.push(<Chip key="outcome" size="small" variant="outlined" label={t(`runNumbers.outcome.${run.outcome}`, { defaultValue: run.outcome })} data-testid={`${testId}-outcome`} />);
    }
    const took = run.started !== null && run.finished !== null
      ? <DurationText start={new Date(run.started).getTime()} end={new Date(run.finished).getTime()} testId={`${testId}-duration-time`} />
      : null;
    const used = tokensOf(run.summary);
    const own = run.own_cost_usd === null ? null
      : run.revision && run.session_cost_usd !== null ? t("runNumbers.ownWithSession", { own: usd(run.own_cost_usd), session: usd(run.session_cost_usd) })
        : usd(run.own_cost_usd);
    figures.push(
      <Figure key="duration" name={t("runNumbers.duration")} value={took} testId={`${testId}-duration`} />,
      <Figure key="turns" name={t("runNumbers.turns")} value={run.summary?.turns == null ? null : grouped(run.summary.turns)} testId={`${testId}-turns`} />,
      <Figure key="tokens" name={t("runNumbers.tokens")} words testId={`${testId}-tokens`}
        title={used === null ? undefined : t("runNumbers.tokensExact", { input: grouped(used.input), cacheRead: grouped(used.cacheRead), output: grouped(used.output) })}
        value={used === null ? null : t("runNumbers.tokensValue", {
          input: tokens(used.input), output: tokens(used.output), cached: used.cached === null ? 0 : Math.round(used.cached * 100),
        })} />,
      <Figure key="own" name={t("runNumbers.ownCost")} value={own} words={run.revision} title={t("runNumbers.ownCostHelp")} testId={`${testId}-own`} />,
    );
    if (run.timeLimitMin !== null) {
      figures.push(<Figure key="limit" name={t("runNumbers.limit")} value={t("runNumbers.limitValue", { min: run.timeLimitMin })} words title={t("runNumbers.limitHelp")} testId={`${testId}-limit`} />);
    }
    if (run.prs.length > 0) {
      figures.push(
        <Box key="prs" component="span" sx={{ display: "inline-flex", gap: 0.75, alignItems: "center", flexWrap: "wrap" }} data-testid={`${testId}-prs`}>
          <Box component="span" sx={{ typography: "caption", color: "text.secondary" }}>{t("runNumbers.prs")}</Box>
          {run.prs.map((url) => (
            <Link key={url} href={url} target="_blank" rel="noreferrer" variant="caption" dir="ltr">
              {url.replace(/^https:\/\/github\.com\//, "").replace("/pull/", "#")}
            </Link>
          ))}
        </Box>,
      );
    }
  }

  return (
    <Box component="span" role="group" aria-label={t("runNumbers.label")} sx={{ display: "contents" }} data-testid={testId}>
      {figures}
    </Box>
  );
}
