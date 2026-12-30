import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";

import type { SetupRun } from "../../api/setup";
import { StateBadge } from "../../design-system/components/feedback";
import { ExpandableRow } from "../../design-system/components/lists";
import { runBadge } from "../projects/runActivityState";
import { isLive } from "../projects/useSetupRun";
import RunNumbers from "./RunNumbers";
import { fromSetupRun } from "./runNumbers";

type Shared = {
  /** The panel of a run, when its row opens: `own` is the newest's. */
  render: (run: SetupRun, own: boolean, testId: string) => ReactNode;
  /** More chips beside a run's state: what it is, where the rows aren't all of one kind. */
  meta?: (run: SetupRun, testId: string) => ReactNode;
  headingLevel?: 2 | 3 | 4;
};

/**
 * **Every run of a role, as the same row** (JSW-25), newest first, on an issue's page and a playground's: its order
 * among them ("2 of 3", counted in the order
 * they started; the newest also "latest"), what it was where it says (a revision of an earlier run, a landing's own
 * review), its state and when. The latest and a live one are open; the latest's panel is the one that acts, on a page
 * that acts on them (its test id `<testId>-run`); the others' `<testId>-row-<id>-panel`, read only. A row's transcript is
 * read only once it opens. Under its plate, open or closed, its numbers (JSW-58, `RunNumbers`: `<row>-numbers`).
 */
export default function RunRows({ runs, testId, ...shared }: Shared & { runs: readonly SetupRun[]; testId: string }) {
  return (
    <Stack sx={{ gap: 1 }} data-testid={`${testId}-rows`}>
      {runs.map((run, i) => (
        <RunRow
          key={run.id}
          run={run}
          order={runs.length - i}
          total={runs.length}
          own={i === 0}
          {...shared}
          panelTestId={i === 0 ? `${testId}-run` : `${testId}-row-${run.id}-panel`}
          testId={`${testId}-row-${run.id}`}
        />
      ))}
    </Stack>
  );
}

function RunRow({ run, order, total, own, render, meta, headingLevel = 2, panelTestId, testId }: Shared & {
  run: SetupRun; order: number; total: number; own: boolean; panelTestId: string; testId: string;
}) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(own || isLive(run));
  const badge = runBadge(run, t);
  const at = run.finished ?? run.created;
  return (
    <ExpandableRow
      title={t("issue.runRow", { id: run.id })}
      meta={
        <>
          <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} />
          {meta?.(run, testId)}
          <Chip size="small" variant="outlined" label={t(order === total ? "issue.runOrderLatest" : "issue.runOrder", { n: order, total })} data-testid={`${testId}-order`} />
          {run.landing_review !== null && <Chip size="small" color="info" variant="outlined" label={t("issue.runLandingReview")} data-testid={`${testId}-landing-review`} />}
          {/* A chat's turn goes on from the one before it: no revision. */}
          {run.revises !== null && run.kind !== "playground" && <Chip size="small" variant="outlined" label={t(run.continues === true ? "timeline.run.continues" : "issue.runRevises", { id: run.revises })} data-testid={`${testId}-revises`} />}
        </>
      }
      preview={<span dir="ltr">{new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(at))}</span>}
      figures={<RunNumbers run={fromSetupRun(run)} testId={`${testId}-numbers`} />}
      tone={own ? "info" : "neutral"}
      expanded={open}
      onChange={setOpen}
      headingLevel={headingLevel}
      testId={testId}
    >
      {open ? render(run, own, panelTestId) : null}
    </ExpandableRow>
  );
}
