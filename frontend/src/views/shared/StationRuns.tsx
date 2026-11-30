import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";

import type { SetupRun } from "../../api/setup";
import type { StationBadge, StationRun } from "../../api/types";
import { StateBadge } from "../../design-system/components/feedback";
import { ExpandableRow, KeyValueList } from "../../design-system/components/lists";
import { runBadge } from "../projects/runActivityState";
import RunNumbers from "./RunNumbers";
import { fromStationRun } from "./runNumbers";
import { stationWaiting } from "./stationWaiting";
import { runTeamText } from "./teamText";

/** A station's badge (JSW-46): its name, and "stale" when its copies may be behind. */
export function StationChip({ station, testId }: { station: Pick<StationBadge, "name" | "stale">; testId: string }) {
  const { t } = useTranslation();
  return (
    <Chip
      size="small"
      variant="outlined"
      color={station.stale ? "warning" : "default"}
      label={station.stale ? t("issue.station.stale", { station: station.name }) : station.name}
      title={station.stale ? t("issue.station.staleTitle", { station: station.name }) : undefined}
      data-testid={testId}
    />
  );
}

/**
 * **A station's copied runs** (JSW-46): each the station's run as its last copy has it, read only, with its station's
 * badge. Its end shows its outcome, cost and report; an open card says "answer on pc2", and the link opens the issue on
 * the station's own UI (when the hub knows its web address): acting on it is the station's. Its row shows the same
 * numbers as this station's runs (JSW-58), from what the copy carries; the rest is unmeasured.
 */
export default function StationRuns({ runs, testId }: { runs: StationRun[]; testId: string }) {
  const { t } = useTranslation();
  if (runs.length === 0) return null;
  return (
    <Stack component="section" aria-labelledby={`${testId}-title`} sx={{ gap: 1 }} data-testid={testId}>
      <Typography variant="subtitle1" component="h3" id={`${testId}-title`}>{t("issue.station.title")}</Typography>
      <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("issue.station.intro")}</Typography>
      {runs.map((run, i) => (
        <StationRunRow key={run.global_id} run={run} first={i === 0} testId={`${testId}-${run.station.name}-${run.id}`} />
      ))}
    </Stack>
  );
}

function StationRunRow({ run, first, testId }: { run: StationRun; first: boolean; testId: string }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(first || run.status === "running" || run.status === "queued");
  const station = run.station.name;
  const waiting = stationWaiting(run);
  const badge = waiting
    ? { state: "waiting" as const, label: t("issue.waitingOn.station", { station }) }
    : runBadge({ status: run.status, waiting: run.waiting, outcome: run.outcome as SetupRun["outcome"] }, t);
  const when = (v: string | null) => (v ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)) : "—");
  const usd = (v: number | null) => (v === null ? t("issue.station.unmeasured") : new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(v));
  const team = runTeamText(run.team, t);
  const prs = [...new Set([...run.prs.map((p) => p.url), ...(run.pr_url ? [run.pr_url] : [])])];
  return (
    <ExpandableRow
      title={t("issue.station.runRow", { id: run.id, station })}
      meta={
        <>
          <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} />
          <StationChip station={run.station} testId={`${testId}-station`} />
          <Chip size="small" variant="outlined" label={t(`issue.roles.${run.kind}`)} />
        </>
      }
      preview={<span dir="ltr">{when(run.finished ?? run.created)}</span>}
      figures={<RunNumbers run={fromStationRun(run)} testId={`${testId}-numbers`} />}
      tone="neutral"
      expanded={open}
      onChange={setOpen}
      headingLevel={4}
      testId={testId}
    >
      {open ? (
        <Stack sx={{ gap: 1.5 }}>
          <KeyValueList
            testId={`${testId}-fields`}
            rows={[
              { id: "outcome", label: t("issue.station.fields.outcome"), value: run.outcome || t("issue.station.noOutcome"), dir: "ltr" },
              { id: "cost", label: t("issue.station.fields.cost"), value: <span data-testid={`${testId}-cost`}>{usd(run.cost_usd)}</span> },
              { id: "own", label: t("issue.station.fields.ownCost"), value: usd(run.own_cost_usd) },
              { id: "profile", label: t("issue.station.fields.profile"), value: [run.profile, run.model, run.effort].filter(Boolean).join(" · ") || "—", dir: "ltr" },
              ...(team === null ? [] : [{ id: "team", label: t("issue.station.fields.team"), value: <span data-testid={`${testId}-team`}>{team}</span>, dir: "ltr" as const }]),
              { id: "started", label: t("issue.station.fields.started"), value: when(run.started), dir: "ltr" },
              { id: "finished", label: t("issue.station.fields.finished"), value: when(run.finished), dir: "ltr" },
              {
                id: "prs", label: t("issue.station.fields.prs"),
                value: prs.length === 0 ? "—" : (
                  <Stack component="span" sx={{ gap: 0.5 }}>
                    {prs.map((url) => <Link key={url} href={url} target="_blank" rel="noreferrer" dir="ltr">{url.replace(/^https:\/\/github\.com\//, "")}</Link>)}
                  </Stack>
                ),
              },
              {
                id: "cards", label: t("issue.station.fields.cards"),
                value: run.asks.length === 0 ? t("issue.station.noCards") : (
                  <Stack component="span" sx={{ gap: 0.5 }} data-testid={`${testId}-cards`}>
                    {run.asks.map((ask, i) => (
                      <span key={ask.id ?? i}>
                        <span dir="auto">{ask.questions.join(" · ") || ask.tool_name}</span>
                        {" — "}
                        <span>{ask.status === "pending" && run.status === "running" ? t("issue.station.waitingCard", { station }) : t("issue.station.card", { kind: ask.kind, status: ask.status })}</span>
                      </span>
                    ))}
                  </Stack>
                ),
              },
              { id: "copied", label: t("issue.station.fields.copied"), value: when(run.copied_at), dir: "ltr" },
            ]}
          />
          {run.error !== "" && (
            <Box>
              <Typography variant="subtitle2" component="h5">{t("issue.station.fields.error")}</Typography>
              <Box component="pre" dir="auto" sx={{ m: 0, whiteSpace: "pre-wrap", color: "error.main", fontSize: "body2.fontSize" }}>{run.error}</Box>
            </Box>
          )}
          {run.report !== "" && (
            <Box>
              <Typography variant="subtitle2" component="h5">{t("issue.station.fields.report")}</Typography>
              <Box component="pre" dir="auto" sx={{ m: 0, whiteSpace: "pre-wrap", fontSize: "body2.fontSize", maxHeight: 360, overflow: "auto" }} data-testid={`${testId}-report`}>
                {run.report}
              </Box>
            </Box>
          )}
          {run.link !== "" ? (
            <Box>
              <Button variant="outlined" size="small" href={run.link} target="_blank" rel="noreferrer" endIcon={<OpenInNewRoundedIcon />} data-testid={`${testId}-open`}>
                {t("issue.station.open", { station })}
              </Button>
            </Box>
          ) : (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-no-link`}>{t("issue.station.noLink", { station })}</Typography>
          )}
        </Stack>
      ) : null}
    </ExpandableRow>
  );
}
