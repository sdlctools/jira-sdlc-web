import { useEffect, useState, type MouseEvent } from "react";
import { useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import { ApiError, refusalText } from "../../api/client";
import { cancelJob, getJob, resumeJob, retryJob, revisePlan, runPlan, takeOverJob, wipeJobEnvironment, type JobDetail, type JobRun, type NodeRuns } from "../../api/jobs";
import type { RunAsk } from "../../api/setup";
import { ConversationGrid, type ConversationTile } from "../../blocks/conversations";
import { BaseDialog, ConfirmDialog } from "../../design-system/components/dialogs";
import { AttentionMark, InlineAlert, StateBadge, useSnackbar } from "../../design-system/components/feedback";
import { KeyValueList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { usePrefersReducedMotion } from "../../design-system/theme";
import { compactNumber, duration } from "../../lib/workspace/format";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import RunAsks from "../projects/AskCards";
import { ResumeNowButton } from "../projects/RunActivity";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import EpicField from "../shared/EpicField";
import TranscriptView from "../shared/TranscriptView";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";
import { useNow } from "../shared/useNow";
import JobEnvironment from "./JobEnvironment";
import { JOB_STATE, aboutJob, askSummary, isJobLive, costOf, linesOnce, runState, secondsOf, tokensUsed } from "./jobFormat";
import PlanCard from "./PlanCard";
import { useJobRuns } from "./useJobRuns";

/** The id of a run's cards' region on its tile: the plan row's link leads there (JSW-66). */
const asksRegionId = (runId: number) => `job-run-${runId}-asks-region`;

/**
 * **A job's page** (JSW-62, `/projects/:slug/jobs/:jobId`): what it runs (its kind's skill, or JSW-63 a prompt job's
 * instruction, shown in full), its state and what waits on whom (the plan card while the
 * plan waits for the user, a stop and its Retry, a pause until the usage limit's reset, a terminal job's Take over),
 * the plan as proposed and as it ran with each node's state, cost and time, the conversation grid (every run of the
 * job, live, its cards answerable in place, each opening into its full transcript) and the report. A run that waits on
 * an ask (JSW-66) is marked on its plan row and its tile, the ask's first line beside it, the row's link leading to the
 * tile's cards, and the header counts them. JSW-101: its environment (the main checkout, or a worktree of its own with or
 * without an instance), wiped from here once the job has ended.
 */
export default function JobMain() {
  const { t, i18n } = useTranslation();
  const { slug = "", jobId = "" } = useParams();
  const id = Number(jobId);
  const staff = useIsStaff();
  const snackbar = useSnackbar();
  const now = useNow(1000);
  const reducedMotion = usePrefersReducedMotion();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [opened, setOpened] = useState<number | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [busy, setBusy] = useState(false);
  usePageTitle(job?.title);

  const load = () => getJob(id).then((detail) => { setJob(detail); setError(undefined); }, (cause: unknown) => setError(cause));
  useEffect(() => {
    void getJob(id).then((detail) => { setJob(detail); setError(undefined); }, (cause: unknown) => setError(cause));
  }, [id]);
  const runs: JobRun[] = job?.run_details ?? [];
  const runIds = new Set(runs.map((r) => r.id));
  const live = job !== null && isJobLive(job.state);
  useEventRefresh(aboutJob(id, runIds), () => void load(), { active: live, fallbackMs: LIVE_POLL_MS });
  const { logs, answer } = useJobRuns(slug, runs);

  if (job === null) {
    if (error === undefined) return <LoadingLine testId="job-loading">{t("jobs.loading")}</LoadingLine>;
    const missing = error instanceof ApiError && error.status === 404;
    return <InlineAlert severity={missing ? "warning" : "error"} testId="job-error">{missing ? t("jobs.notFound", { id }) : t("jobs.error")}</InlineAlert>;
  }

  const act = async (what: () => Promise<JobDetail>, done: string) => {
    setBusy(true);
    try {
      setJob(await what());
      snackbar.show({ message: done, severity: "success", testId: "job-acted" });
    } catch (cause) {
      snackbar.show({ message: refusalText(cause), severity: "error", testId: "job-refused" });
    } finally {
      setBusy(false);
    }
  };
  const time = (at: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(at));
  const clock = (at: string) => new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(at));
  const money = (usd: number | null) => (usd === null ? t("jobs.notMeasured") : `$${usd.toFixed(2)}`);
  const terminal = job.drive === "terminal";
  const nodeTitle = (node: string) => job.plan.find((n) => n.id === node)?.title ?? job.plan_proposed.find((n) => n.id === node)?.title ?? node;
  const runName = (run: JobRun) => (run.kind === "manager" ? t(`jobs.steps.${run.job_node}`, { defaultValue: run.job_node }) : nodeTitle(run.job_node));

  // What each run waits on. Once its log is read, a run's cards are the log's (answered in place, read again on its
  // `ask.*` events); the job's count is only what the page knew before. Only a running run waits on an ask.
  const waits = new Map(runs.map((run) => {
    const log = logs[run.id];
    const pending = (log?.asks ?? []).filter((a) => a.status === "pending");
    return [run.id, { pending, waiting: log === undefined ? run.waiting : pending.length }] as const;
  }));
  const waitingOn = (runId: number | null) => {
    const run = runId === null ? undefined : runs.find((r) => r.id === runId);
    return run?.status === "running" ? (waits.get(run.id)?.waiting ?? 0) : 0;
  };
  /** A run's pending asks in one line: the first's, and how many more. Empty while its log isn't read yet. */
  const askLine = (pending: readonly RunAsk[]) => {
    if (pending.length === 0) return undefined;
    const { tool, text } = askSummary(pending[0]);
    const first = tool === null ? text : text === "" ? tool : t("jobs.asks.permission", { tool, text });
    return pending.length > 1 ? `${first} ${t("jobs.asks.more", { count: pending.length - 1 })}` : first;
  };
  const runsWaiting = runs.filter((run) => waitingOn(run.id) > 0).length;
  /** The plan row's link: to the run's cards on its tile, the focus moved there (no separate run page). */
  const openAsks = (runId: number) => (event: MouseEvent) => {
    const target = document.getElementById(asksRegionId(runId)) ?? document.getElementById("job-conversations-heading");
    if (target === null) return;
    event.preventDefault();
    target.scrollIntoView?.({ behavior: reducedMotion ? "auto" : "smooth", block: "center" });
    target.focus({ preventScroll: true });
  };

  const tiles: ConversationTile[] = runs.map((run) => {
    const log = logs[run.id];
    const tokens = tokensUsed(run);
    const cost = costOf(run);
    const seconds = secondsOf(run, now);
    const { pending, waiting } = waits.get(run.id) ?? { pending: [], waiting: run.waiting };
    const waitsReset = run.status === "queued" && run.not_before && new Date(run.not_before).getTime() > now;
    return {
      id: run.id,
      name: runName(run) + (run.revises !== null ? ` (${t("jobs.resumed")})` : ""),
      role: t(`teams.roles.${run.role || (run.kind === "manager" ? "manager" : "reviewer")}`),
      state: runState({ status: run.status, waiting }),
      stateLabel: run.status === "running" && waiting > 0 ? t("jobs.waitingForYou")
        : run.status === "queued" ? t("jobs.queued")
          : run.outcome === "context_limit" ? t("setup.runs.contextLimit.reached") : t(`jobs.runStatus.${run.status}`),
      figures: [
        ...(tokens !== null ? [t("jobs.figures.tokens", { n: compactNumber(tokens, i18n.language) })] : []),
        ...(cost !== null ? [t("jobs.figures.cost", { n: cost.toFixed(2) })] : []),
        ...(seconds !== null ? [duration(seconds)] : []),
      ],
      lines: log === undefined ? [] : linesOnce(log.entries),
      note: waitsReset ? t("jobs.queuedUntil", { at: clock(run.not_before!) }) : undefined,
      cards: pending.length > 0 ? (
        <RunAsks asks={pending} staff={staff} onAnswer={(ask, decision) => answer(run.id, ask, decision)} testId={`job-run-${run.id}-asks`} />
      ) : undefined,
      cardsId: asksRegionId(run.id),
      attention: waitingOn(run.id) > 0 ? { label: t("jobs.asks.mark"), line: askLine(pending) } : undefined,
    };
  });

  const nodeColumns: DataTableColumn<NodeRuns, "node" | "role" | "size" | "status" | "cost" | "time">[] = [
    // The cell follows the page's direction (the row's edge and its ask line do); the node's name is data, `dir="auto"`.
    { id: "node", header: t("jobs.nodeColumns.node"), wrap: true, render: (n) => {
      const name = <span dir="auto"><strong>{n.title}</strong> <Box component="span" dir="ltr" sx={{ color: "text.secondary", fontFamily: "monospace" }}>{n.id}</Box></span>;
      if (n.run === null || waitingOn(n.run) === 0) return name;
      const line = askLine(waits.get(n.run)?.pending ?? []);
      return (
        <Stack sx={{ gap: 0.25, minWidth: 0 }}>
          {name}
          <Stack direction="row" sx={{ gap: 0.75, alignItems: "center", minWidth: 0 }} data-testid={`job-node-${n.id}-ask`}>
            <AttentionMark label={t("jobs.asks.mark")} testId={`job-node-${n.id}-attention`} />
            {line !== undefined && (
              <Typography variant="body2" dir="auto" data-testid={`job-node-${n.id}-ask-line`}
                sx={{ minWidth: 0, maxWidth: "48ch", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {line}
              </Typography>
            )}
            <Link href={`#${asksRegionId(n.run)}`} onClick={openAsks(n.run)} aria-label={t("jobs.asks.openLabel", { node: n.title })}
              variant="body2" sx={{ flexShrink: 0 }} data-testid={`job-node-${n.id}-open-ask`}>
              {t("jobs.asks.open")}
            </Link>
          </Stack>
        </Stack>
      );
    } },
    { id: "role", header: t("jobs.nodeColumns.role"), render: (n) => t(`teams.roles.${n.role}`) },
    { id: "size", header: t("jobs.nodeColumns.size"), dir: "ltr", render: (n) => (n.size === null ? "—" : String(n.size)) },
    { id: "status", header: t("jobs.nodeColumns.status"), render: (n) => {
      if (n.status === "") return "—";
      const waiting = waitingOn(n.run);
      return <StateBadge state={runState({ status: n.status, waiting })} label={n.status === "running" && waiting > 0 ? t("jobs.waitingForYou") : t(`jobs.runStatus.${n.status}`)} variant="text" testId={`job-node-${n.id}-state`} />;
    } },
    { id: "cost", header: t("jobs.nodeColumns.cost"), dir: "ltr", render: (n) => (n.runs.length === 0 ? "—" : money(n.cost_usd)) },
    { id: "time", header: t("jobs.nodeColumns.time"), dir: "ltr", render: (n) => (n.seconds === null ? "—" : duration(n.seconds)) },
  ];
  const openedRun = runs.find((r) => r.id === opened) ?? null;

  return (
    <Stack sx={{ gap: 3 }}>
      <ScreenHeader
        title={job.title}
        subtitle={job.type === "prompt" ? t("jobs.promptJob") : (
          <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{`${job.skill.startsWith("/") ? "" : "/"}${job.skill} ${job.args}`.trim()}</Box>
        )}
        actions={
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
            <StateBadge state={JOB_STATE[job.state]} label={t(`jobs.states.${job.state}`)} testId="job-state" />
            {runsWaiting > 0 && <StateBadge state="waiting" label={t("jobs.asks.runsWaiting", { count: runsWaiting })} testId="job-runs-waiting" />}
            {staff && (isJobLive(job.state) || job.state === "stopped") ? (
              <Button color="error" disabled={busy} onClick={() => setCancelling(true)} data-testid="job-cancel">{t("jobs.actions.cancel")}</Button>
            ) : null}
          </Stack>
        }
      />
      <SignInHint text={t("jobs.signIn")} testId="job-sign-in-hint" />
      <EpicField slug={slug} kind="job" id={job.id} epic={job.epic} staff={staff} onChanged={() => void load()} testId="job-epic" />
      {job.state === "stopped" && (
        <InlineAlert severity="error" title={t("jobs.stoppedTitle")} testId="job-stopped"
          action={staff ? <Button color="inherit" disabled={busy} onClick={() => act(() => retryJob(id), t("jobs.retried", { id }))} data-testid="job-retry">{t("jobs.actions.retry")}</Button> : undefined}>
          <span dir="auto">{job.stop_reason}</span> {t("jobs.stoppedHelp")}
        </InlineAlert>
      )}
      {job.paused !== null && (
        <InlineAlert severity="warning" testId="job-paused"
          action={staff ? <ResumeNowButton disabled={busy} onClick={() => void act(() => resumeJob(id), t("jobs.resumedNow", { id }))} testId="job-resume-now" /> : undefined}>
          {t("jobs.paused", { window: t(`jobs.windows.${job.paused.window}`, { defaultValue: job.paused.window }), at: clock(job.paused.resumes_at) })}
        </InlineAlert>
      )}
      {terminal && isJobLive(job.state) && (
        <InlineAlert severity="info" testId="job-terminal"
          action={staff && job.can_take_over ? <Button color="inherit" disabled={busy} onClick={() => act(() => takeOverJob(id), t("jobs.takenOver", { id }))} data-testid="job-take-over">{t("jobs.actions.takeOver")}</Button> : undefined}>
          {t("jobs.terminal", { driver: job.driver ?? "—" })} {job.can_take_over ? t("jobs.takeOverHelp") : ""}
        </InlineAlert>
      )}
      <KeyValueList
        testId="job-summary"
        rows={[
          ...(job.type === "skill" ? [{ id: "kind", label: t("jobs.summary.kind"), value: job.kind?.title ?? t("jobs.kindRemoved"), dir: "auto" as const }] : []),
          { id: "drive", label: t("jobs.summary.drive"), value: t(`jobs.drives.${job.drive}`) },
          { id: "team", label: t("jobs.summary.team"), value: job.team?.name ?? t("jobs.builtinTeam"), dir: "ltr" },
          { id: "by", label: t("jobs.summary.by"), value: job.by, dir: "auto" },
          { id: "created", label: t("jobs.summary.created"), value: time(job.created), dir: "ltr" },
          { id: "cost", label: live ? t("jobs.summary.cost") : t("jobs.summary.costTotal"), value: money(job.cost_usd), dir: "ltr" },
          { id: "time", label: t("jobs.summary.time"), value: job.seconds === null ? "—" : duration(job.seconds), dir: "ltr" },
          ...(job.session_id ? [{ id: "session", label: t("jobs.summary.session"), value: job.session_id, dir: "ltr" as const }] : []),
        ]}
      />

      {job.prompt !== "" && (
        <Stack component="section" aria-labelledby="job-prompt-heading" sx={{ gap: 1 }}>
          <Typography id="job-prompt-heading" variant="h6" component="h2">{t("jobs.promptHeading")}</Typography>
          <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }} data-testid="job-prompt">{job.prompt}</Typography>
        </Stack>
      )}

      <JobEnvironment jobId={job.id} environment={job.environment} staff={staff} busy={busy}
        onWipe={() => void act(() => wipeJobEnvironment(id), t("jobs.environment.wiped", { id }))} />

      <Stack component="section" aria-labelledby="job-plan-heading" sx={{ gap: 1.5 }}>
        <Typography id="job-plan-heading" variant="h6" component="h2">{t("jobs.planHeading")}</Typography>
        {job.state === "plan_ready" ? (
          <PlanCard
            key={job.id}
            proposed={job.plan_proposed}
            canAnswer={staff}
            byline={terminal ? t("jobs.card.terminal", { driver: job.driver ?? "—" }) : undefined}
            onRun={async (edits) => { setJob(await runPlan(id, edits)); snackbar.show({ message: t("jobs.card.ran"), severity: "success", testId: "job-ran" }); }}
            onRevise={async (note) => { setJob(await revisePlan(id, note)); snackbar.show({ message: t("jobs.card.revised"), severity: "success", testId: "job-revised" }); }}
            testId="job-plan-card"
          />
        ) : job.node_runs.length === 0 ? (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="job-no-plan">{t("jobs.noPlan")}</Typography>
        ) : (
          <>
            <Typography variant="subtitle2" component="h3">{job.plan.length > 0 ? t("jobs.planAsRun") : t("jobs.planProposed")}</Typography>
            <DataTable<NodeRuns, "node" | "role" | "size" | "status" | "cost" | "time">
              columns={nodeColumns}
              rows={job.node_runs}
              rowId={(n) => n.id}
              rowAttention={(n) => waitingOn(n.run) > 0}
              density="dense"
              emptyLabel={t("jobs.noPlan")}
              ariaLabel={t("jobs.planAsRun")}
              testId="job-nodes"
            />
          </>
        )}
        {job.plan_edits.length > 0 && (
          <Box data-testid="job-edits">
            <Typography variant="subtitle2" component="h3">{t("jobs.edits")}</Typography>
            <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
              {job.plan_edits.map((e, i) => (
                <Typography key={i} component="li" variant="body2" dir="auto">
                  {e.op === "merge" ? t("jobs.editLine.merge", { nodes: e.nodes.join(", "), into: e.into ?? e.nodes[0] })
                    : t(`jobs.editLine.${e.op}`, { node: "node" in e ? e.node : "" })} · {e.by}
                </Typography>
              ))}
            </Box>
          </Box>
        )}
        {job.plan_notes.length > 0 && (
          <Box data-testid="job-notes">
            <Typography variant="subtitle2" component="h3">{t("jobs.notes")}</Typography>
            <Box component="ul" sx={{ m: 0, paddingInlineStart: 2.5 }}>
              {job.plan_notes.map((n, i) => <Typography key={i} component="li" variant="body2" dir="auto">{n.note} · {n.by}</Typography>)}
            </Box>
          </Box>
        )}
      </Stack>

      <Stack component="section" aria-labelledby="job-conversations-heading" sx={{ gap: 1.5 }}>
        <Typography id="job-conversations-heading" variant="h6" component="h2">{t("jobs.conversations")}</Typography>
        <ConversationGrid
          tiles={tiles}
          openLabel={(tile) => t("jobs.openTranscript", { name: tile.name })}
          linesLabel={(tile) => t("jobs.linesOf", { name: tile.name })}
          onOpen={(runId) => setOpened(Number(runId))}
          noLinesLabel={t("jobs.noLines")}
          emptyLabel={t("jobs.noConversations")}
          ariaLabel={t("jobs.conversationsLabel")}
          testId="job-grid"
        />
      </Stack>

      <Stack component="section" aria-labelledby="job-report-heading" sx={{ gap: 1.5 }}>
        <Typography id="job-report-heading" variant="h6" component="h2">{t("jobs.report")}</Typography>
        {job.report_text === null ? (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="job-no-report">{t("jobs.noReport")}</Typography>
        ) : (
          <>
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="job-report-path">
              {t("jobs.reportAt", { path: job.report_path || job.report || "", when: job.report_at ? time(job.report_at) : "" })}
            </Typography>
            <Box dir="auto" data-testid="job-report">
              <MarkdownText markdown={job.report_text} headingOffset={2} testId="job-report-text" />
            </Box>
          </>
        )}
      </Stack>

      {openedRun !== null && (
        <BaseDialog open onClose={() => setOpened(null)} title={t("jobs.transcriptTitle", { name: runName(openedRun) })} width="full" dividers
          actions={<Button onClick={() => setOpened(null)} data-testid="job-transcript-close">{t("jobs.close")}</Button>} testId="job-transcript">
          <TranscriptView entries={logs[openedRun.id]?.entries ?? []} live={openedRun.status === "running"} label={t("jobs.transcriptLabel", { name: runName(openedRun) })}
            emptyText={t("jobs.transcriptEmpty")} testId="job-transcript-view" />
        </BaseDialog>
      )}
      <ConfirmDialog
        open={cancelling}
        onClose={() => setCancelling(false)}
        onConfirm={() => { setCancelling(false); void act(() => cancelJob(id), t("jobs.cancelled", { id })); }}
        title={t("jobs.actions.cancel")}
        message={t("jobs.cancelConfirm", { id })}
        confirmLabel={t("jobs.actions.cancel")}
        cancelLabel={t("jobs.dialogCancel")}
        tone="destructive"
        testId="job-cancel-confirm"
      />
    </Stack>
  );
}
