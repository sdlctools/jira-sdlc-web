import { Fragment, useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { getRun, type RunDetail } from "../../api/setup";
import type { IssueStage, IssueStageRun, IssueWork, StationRun } from "../../api/types";
import { BaseDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { KeyValueList } from "../../design-system/components/lists";
import { StageStepper, type StageStepperItem, type StageStepperState } from "../../design-system/components/navigation";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import { LandingLine } from "../projects/MergePanel";
import { runBadge } from "../projects/runActivityState";
import type { When } from "../projects/instanceState";
import { browseUrl } from "../shared/issueRows";
import { StationChip } from "../shared/StationRuns";
import { useLoad } from "../shared/useLoad";
import { actionText, clip, reasonText, stoppedText, tabOf, visualState } from "./stageText";
import { whoText } from "./whoText";

const STATES: readonly StageStepperState[] = ["done", "running", "failed", "warning", "waiting", "skipped", "unknown"];

function doingText(stage: IssueStage, t: TFunction, when: When): string {
  if (stage.doing === "queued" && stage.run?.not_before) return t("issue.stages.doing.queuedUntil", { time: when(stage.run.not_before) });
  return stage.doing === "" ? "" : t(`issue.stages.doing.${stage.doing}`);
}

function Detail({ stage, when, testId }: { stage: IssueStage; when: When; testId: string }) {
  const { t } = useTranslation();
  const parts: ReactNode[] = [];
  const reason = reasonText(stage, t);
  if (stage.state === "done" || stage.state === "now") {
    const doing = stage.state === "now" ? doingText(stage, t, when) : "";
    if (doing !== "") parts.push(<span key="doing">{doing}</span>);
    if (stage.state === "now" && stage.stopped != null && stage.stopped.why !== "full") {
      parts.push(<span key="stopped" dir="auto" data-testid={`${testId}-stopped`}>{stoppedText(stage.stopped, when, t)}</span>);
    }
    if (stage.state === "done" && stage.at !== null) parts.push(<span key="at" dir="ltr">{when(stage.at)}</span>);
    const who = stage.state === "done" ? whoText(stage.who, t) : "";
    if (who !== "") parts.push(<span key="who" dir="auto" data-testid={`${testId}-who`}>{who}</span>);
  }
  if (reason !== "") parts.push(<span key="reason" data-testid={`${testId}-reason`}>{reason}</span>);
  if (stage.count > 1) {
    parts.push(<span key="count" data-testid={`${testId}-count`}>{t(stage.id === "resolution" ? "issue.stages.countResolutions" : "issue.stages.count", { count: stage.count })}</span>);
  }
  if (stage.station !== null) parts.push(<StationChip key="station" station={{ name: stage.station, stale: false }} testId={`${testId}-station`} />);
  if (stage.prs.length > 0 && (stage.state === "done" || stage.action !== "merge")) {
    parts.push(
      <span key="prs">
        {stage.prs.map((pr, i) => (
          <Fragment key={pr.url}>
            {i > 0 && ", "}
            <Link href={pr.url} target="_blank" rel="noreferrer" dir="ltr">#{pr.number}</Link>
          </Fragment>
        ))}
      </span>,
    );
  }
  // A skipped QA's own reason, the verdict asking for changes, a failure, the pause: shown as the records say them.
  const note = stage.reason === "qa_no_browser" ? "" : stage.note;
  const showNote = note !== "" && (stage.state === "now" || stage.state === "skipped" || stage.tone === "warning");
  if (parts.length === 0 && !showNote) return null;
  return (
    <span data-testid={`${testId}-detail`}>
      {parts.map((part, i) => <Fragment key={i}>{i > 0 && " · "}{part}</Fragment>)}
      {showNote && (
        <span style={{ display: "block" }} dir="auto" title={note} data-testid={`${testId}-note`}>{clip(note)}</span>
      )}
    </span>
  );
}

/**
 * **The issue's stages across the page** (JSW-57), under its title on every tab: planned, approved, executor, QA,
 * reviewer, the merges (member PRs, the landing's reviewer, the landing PR; a single repo's one PR) and Done, with a
 * merge-conflict pause as its own stage where it paused the flow. The server derives them on each read of the issue's
 * work (`core/issue_stages.py`), so they refresh with the rest of the view. Each is done (when, who, its PRs), now
 * (what is going, or the user's next step, linked to where it is done) or still to come; a skipped one says why. A
 * stage with a run or a landing opens its summary in a dialog.
 */
export default function IssueStages({ work, when, testId }: { work: IssueWork; when: When; testId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<IssueStage | null>(null);
  const stages = work.stages ?? [];
  if (stages.length === 0) return null;
  const key = work.key;
  const jira = browseUrl(work.project, key);
  const tabLink = (tab: string) => ({ component: RouterLink, to: tab === "" ? `/issues/${key}` : `/issues/${key}/${tab}` });

  const items: StageStepperItem[] = stages.map((stage) => {
    const words = actionText(stage, t);
    let action: StageStepperItem["action"];
    if (words !== "") {
      if (stage.action === "done") action = jira !== undefined ? { label: words, link: { href: jira, target: "_blank", rel: "noreferrer" } } : undefined;
      else if (stage.action === "station" && stage.run?.link) action = { label: words, link: { href: stage.run.link, target: "_blank", rel: "noreferrer" } };
      else if (stage.action === "approve") action = { label: words, link: tabLink("description") };
      // The verdict is the reviewer's run, but the revision starts from the executor's panel.
      else if (stage.action === "revise") action = { label: words, link: tabLink("executor") };
      else action = { label: words, link: tabLink(tabOf(stage)) };
    }
    const opens = (stage.state === "done" || stage.state === "now") && (stage.run !== null || stage.landing !== null);
    return {
      id: stage.id,
      label: t(`issue.stages.name.${stage.id}`),
      state: visualState(stage),
      current: stage.state === "now",
      detail: <Detail stage={stage} when={when} testId={`${testId}-${stage.id}`} />,
      action,
      onSelect: opens ? () => setOpen(stage) : undefined,
    };
  });
  const doneWithoutJira = stages.find((s) => s.state === "now" && s.action === "done" && jira === undefined);
  if (doneWithoutJira !== undefined) {
    const item = items.find((i) => i.id === "done");
    if (item !== undefined) item.detail = actionText(doneWithoutJira, t);
  }

  return (
    <>
      <StageStepper
        items={items}
        stateLabels={Object.fromEntries(STATES.map((s) => [s, t(`issue.stages.state.${s}`)])) as Record<StageStepperState, string>}
        ariaLabel={t("issue.stages.ariaLabel")}
        testId={testId}
      />
      {open !== null && (
        <StageSummary stage={open} work={work} when={when} onClose={() => setOpen(null)} testId={`${testId}-summary`} />
      )}
    </>
  );
}

type SummaryProps = { stage: IssueStage; work: IssueWork; when: When; onClose: () => void; testId: string };

/** A stage's summary without leaving the page: its latest run's outcome, report, PRs and cost (a link to its role's tab
 * for the transcript), and the landing's steps for a merge stage. */
function StageSummary({ stage, work, when, onClose, testId }: SummaryProps) {
  const { t } = useTranslation();
  const name = t(`issue.stages.name.${stage.id}`);
  const tab = tabOf(stage);
  const landing = stage.landing !== null ? work.landings.find((l) => l.id === stage.landing) : undefined;
  const run = stage.run;
  return (
    <BaseDialog
      open
      onClose={onClose}
      title={t("issue.stages.summary.title", { stage: name })}
      width="sm"
      dividers
      testId={testId}
      actions={
        <>
          {tab !== "" && (
            <Button component={RouterLink} to={`/issues/${work.key}/${tab}`} onClick={onClose} data-testid={`${testId}-tab`}>
              {t("issue.stages.summary.openTab", { tab: t(`issue.tabs.${tab}`) })}
            </Button>
          )}
          <Button variant="contained" onClick={onClose} data-testid={`${testId}-close`}>{t("issue.stages.summary.close")}</Button>
        </>
      }
    >
      <Stack sx={{ gap: 2 }}>
        {run !== null && (run.station === "hub"
          ? <HubRunSummary run={run} when={when} testId={`${testId}-run`} />
          : <StationRunSummary run={run} copies={work.station_runs ?? []} when={when} testId={`${testId}-run`} />)}
        {stage.landing !== null && (
          landing !== undefined ? (
            <Stack sx={{ gap: 0.5 }}>
              <Typography variant="subtitle2" component="h3">{t("issue.stages.summary.landing", { id: landing.id })}</Typography>
              <LandingLine landing={landing} when={when} testId={`${testId}-landing`} />
            </Stack>
          ) : (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-landing-missing`}>
              {t("issue.stages.summary.landingMissing", { id: stage.landing })}
            </Typography>
          )
        )}
      </Stack>
    </BaseDialog>
  );
}

type RunFields = {
  status: RunDetail["status"];
  outcome: string;
  waiting: number;
  marker: string;
  report: string;
  prs: { url: string; number?: number }[];
  cost: number | null;
  finished: string | null;
  created: string;
};

function RunFieldsView({ title, run, when, testId }: { title: string; run: RunFields; when: When; testId: string }) {
  const { t, i18n } = useTranslation();
  const badge = runBadge({ status: run.status, waiting: run.waiting, outcome: run.outcome as RunDetail["outcome"] }, t);
  const cost = run.cost === null
    ? t("issue.stages.summary.costUnmeasured")
    : new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(run.cost);
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      <Typography variant="subtitle2" component="h3">{title}</Typography>
      <KeyValueList
        testId={`${testId}-fields`}
        rows={[
          { id: "state", label: t("issue.stages.summary.outcome"), value: <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} /> },
          ...(run.marker !== "" ? [{ id: "marker", label: t("issue.stages.summary.marker"), value: run.marker, dir: "auto" as const }] : []),
          { id: "when", label: t("issue.stages.summary.when"), value: when(run.finished ?? run.created), dir: "ltr" as const },
          { id: "cost", label: t("issue.stages.summary.cost"), value: <span data-testid={`${testId}-cost`}>{cost}</span> },
          {
            id: "prs",
            label: t("issue.stages.summary.prs"),
            value: run.prs.length === 0 ? t("issue.noPrs") : (
              <Stack component="span" sx={{ gap: 0.5 }}>
                {run.prs.map((pr) => (
                  <Link key={pr.url} href={pr.url} target="_blank" rel="noreferrer" dir="ltr">{pr.url.replace(/^https:\/\/github\.com\//, "")}</Link>
                ))}
              </Stack>
            ),
          },
        ]}
      />
      <Typography variant="subtitle2" component="h3">{t("issue.stages.summary.report")}</Typography>
      {run.report.trim() === ""
        ? <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-no-report`}>{t("issue.stages.summary.noReport")}</Typography>
        : <MarkdownText markdown={run.report} headingOffset={3} dense testId={`${testId}-report`} />}
    </Stack>
  );
}

function HubRunSummary({ run, when, testId }: { run: IssueStageRun; when: When; testId: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getRun(run.id), `stage-run:${run.id}`);
  if (loaded.data === undefined && loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("issue.stages.summary.loading")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-error`}>{t("issue.stages.summary.error")}</InlineAlert>;
  const d = loaded.data;
  const prs = [...d.prs, ...(d.pr_url !== "" && !d.prs.some((p) => p.url === d.pr_url) ? [{ url: d.pr_url }] : [])];
  return (
    <RunFieldsView
      title={t("issue.stages.summary.run", { id: d.id })}
      run={{ status: d.status, outcome: d.outcome, waiting: d.waiting, marker: d.marker, report: d.report, prs,
        cost: d.own_cost_usd ?? d.cost_usd, finished: d.finished, created: d.created }}
      when={when}
      testId={testId}
    />
  );
}

function StationRunSummary({ run, copies, when, testId }: { run: IssueStageRun; copies: StationRun[]; when: When; testId: string }) {
  const { t } = useTranslation();
  const copy = copies.find((c) => c.station.name === run.station && c.id === run.id);
  if (copy === undefined) {
    return <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-missing`}>{t("issue.stages.summary.stationMissing", { station: run.station })}</Typography>;
  }
  const prs = [...copy.prs, ...(copy.pr_url !== "" && !copy.prs.some((p) => p.url === copy.pr_url) ? [{ url: copy.pr_url }] : [])];
  return (
    <Stack sx={{ gap: 1 }}>
      <RunFieldsView
        title={t("issue.stages.summary.stationRun", { id: copy.id, station: copy.station.name })}
        run={{ status: copy.status, outcome: copy.outcome, waiting: copy.waiting, marker: "", report: copy.report, prs,
          cost: copy.own_cost_usd, finished: copy.finished, created: copy.created ?? copy.copied_at }}
        when={when}
        testId={testId}
      />
      {copy.link !== "" && (
        <Link href={copy.link} target="_blank" rel="noreferrer" data-testid={`${testId}-open`}>{t("issue.stages.summary.openStation", { station: copy.station.name })}</Link>
      )}
    </Stack>
  );
}
