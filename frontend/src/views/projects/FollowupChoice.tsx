import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";

import type { Followup } from "../../api/setup";
import { StateBadge } from "../../design-system/components/feedback";
import { CheckboxField, RadioGroupField } from "../../design-system/components/forms";
import { TableFrame } from "../../design-system/components/tables";
import { DEFAULT_LIMITS, followupBadge, SHORT_TURNS, warmLeftMs, windowShare, type FixLength } from "./followup";

/** How often the cache's countdown is read again. */
const TICK_MS = 30_000;

function useNow(every: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}

type Props = { runId: number; followup: Followup; testId: string };

/**
 * **Resume run N, or start fresh** (JSW-38, `backlog/cache-resume-vs-fresh.md` §8): beside a finished run's follow-up,
 * what each choice would cost, from the run's own tokens at the Prices table's rates (API-equivalent, an estimate):
 * the cache's countdown, the session's size, each first request and each turn, and a badge (`followupBadge`), measured
 * by default and refined by two optional inputs. With K set, each estimate also reads as a share of the 5-hour window.
 */
export default function FollowupChoice({ runId, followup, testId }: Props) {
  const { t, i18n } = useTranslation();
  const now = useNow(TICK_MS);
  const [depends, setDepends] = useState(false);
  const [length, setLength] = useState<FixLength | "">("");
  if (!followup.measured || followup.context === null) {
    return (
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-unmeasured`}>
        {t("followup.unmeasured", { why: followup.why })}
      </Typography>
    );
  }
  const left = warmLeftMs(followup.warm_until, now);
  const warm = left > 0;
  const limits = followup.resume_limits ?? DEFAULT_LIMITS;
  const badge = followupBadge({ warm, context: followup.context, depends, length: length === "" ? null : length, limits });
  const est = followup.estimates;
  const money = (dollars: number) => {
    const text = new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD", maximumFractionDigits: dollars < 0.1 ? 3 : 2 }).format(dollars);
    const share = windowShare(dollars, followup.window_k_usd);
    return share === null ? text : t("followup.withShare", { cost: text, share: new Intl.NumberFormat(i18n.language, { maximumFractionDigits: share < 1 ? 1 : 0 }).format(share) });
  };
  const tokens = (n: number) => t("followup.tokens", { n: new Intl.NumberFormat(i18n.language, { notation: "compact", maximumFractionDigits: 0 }).format(n) });
  const none = <Box component="span" sx={{ color: "text.secondary" }}>—</Box>;
  const badgeCell = (choice: "resume" | "fresh") =>
    badge.choice === choice ? (
      <StateBadge state="done" label={t(`followup.badge.${choice}`)} size="small" testId={`${testId}-badge`} />
    ) : null;
  const rows: { key: string; label: string; resume: React.ReactNode; fresh: React.ReactNode }[] = [
    {
      key: "cache",
      label: t("followup.rows.cache"),
      resume: warm ? t("followup.warm", { minutes: Math.ceil(left / 60_000) }) : t("followup.cold"),
      fresh: none,
    },
    { key: "context", label: t("followup.rows.context"), resume: tokens(followup.context), fresh: t("followup.freshContext", { tokens: tokens(est?.fresh.context ?? 48_000) }) },
    {
      key: "first",
      label: t("followup.rows.first"),
      resume: est === null ? none : warm
        ? t("followup.firstWarm", { cost: money(est.resume.first_warm), cold: money(est.resume.first_cold) })
        : t("followup.firstCold", { cost: money(est.resume.first_cold) }),
      fresh: est === null ? none : t("followup.firstFresh", { cost: money(est.fresh.first), rediscovery: money(est.fresh.rediscovery), turns: est.fresh.rediscovery_turns }),
    },
    {
      key: "turn",
      label: t("followup.rows.turn"),
      resume: est === null ? none : money(est.resume.per_turn),
      fresh: est === null ? none : t("followup.freshTurn", { cost: money(est.fresh.per_turn) }),
    },
    { key: "badge", label: t("followup.rows.badge"), resume: badgeCell("resume"), fresh: badgeCell("fresh") },
  ];
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId} data-choice={badge.choice} data-warm={warm ? "yes" : "no"}>
      <Typography variant="subtitle2" component="h5">{t("followup.title", { id: runId })}</Typography>
      <TableFrame ariaLabel={t("followup.tableLabel", { id: runId })} stickyHeader={false} testId={`${testId}-table`}>
        <TableHead>
          <TableRow>
            <TableCell><Box component="span" sx={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)" }}>{t("followup.rows.what")}</Box></TableCell>
            <TableCell>{t("followup.resume", { id: runId })}</TableCell>
            <TableCell>{t("followup.fresh")}</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.key} data-testid={`${testId}-${row.key}`}>
              <TableCell component="th" scope="row">{row.label}</TableCell>
              <TableCell>{row.resume}</TableCell>
              <TableCell>{row.fresh}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </TableFrame>
      <Typography variant="body2" data-testid={`${testId}-why`}>
        {t(`followup.reason.${badge.reason}`, { id: runId, limit: tokens(length === "long" ? limits.long : limits.short) })}
        {badge.hint && ` ${t("followup.hint", { id: runId })}`}
      </Typography>
      <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" }, alignItems: "start" }}>
        <CheckboxField label={t("followup.depends")} checked={depends} onChange={setDepends} size="small" testId={`${testId}-depends`} />
        <RadioGroupField<FixLength | "">
          label={t("followup.length")}
          options={[
            { value: "", label: t("followup.lengths.unsaid") },
            { value: "short", label: t("followup.lengths.short", { turns: SHORT_TURNS }) },
            { value: "long", label: t("followup.lengths.long") },
          ]}
          value={length}
          onChange={setLength}
          row
          size="small"
          testId={`${testId}-length`}
        />
      </Box>
      <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-note`}>
        {est === null ? t("followup.unpriced", { model: followup.model }) : t("followup.apiEquivalent", { model: followup.model })}
        {followup.last_request_source === "finished" && ` ${t("followup.fromFinished")}`}
        {followup.window_k_usd === null && est !== null && ` ${t("followup.noK")}`}
      </Typography>
    </Stack>
  );
}
