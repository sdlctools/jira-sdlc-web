import { useEffect, useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { eventHub, isActivity } from "../../api/events";
import { listJobsIn, type ProjectJob } from "../../api/jobs";
import type { RunActivity } from "../../api/setup";
import type { ActiveIssue, ActiveIssues, PlaygroundBrief } from "../../api/types";
import { getActiveIssues, listProjects } from "../../api/workspace";
import { IssueStatusChip, ProjectKeyChip } from "../../blocks/status";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { ExpandableRow } from "../../design-system/components/lists";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { issuePath } from "../../lib/workspace/issuePath";
import { INSTANCE_FAMILIES } from "../projects/instanceState";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { STATE_BADGE } from "../projects/instanceState";
import { QUIET_TICK_MS, scheduledFor } from "../projects/runActivityState";
import { activityOf } from "../projects/useSetupRun";
import { useNow } from "../shared/useNow";
import { MergeConflictBadges } from "../shared/MergeConflicts";
import { StationChip } from "../shared/StationRuns";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";
import { ACTIVE_JOB_STATES, isJobLive, jobPath } from "../jobs/jobFormat";
import JobProgress from "../jobs/JobProgress";
import { useIsStaff } from "../auth/AuthProvider";
import NewPlaygroundDialog from "../projects/NewPlaygroundDialog";
import PlaygroundAge from "../projects/PlaygroundAge";
import { playgroundPath } from "../projects/playgroundFormat";

const GROUPS = ["waiting", "running", "rest", "quiet"] as const;
type GroupId = (typeof GROUPS)[number];
type Column = "key" | "summary" | "project" | "status" | "stack" | "live" | "merge" | "run";

/**
 * `/active` — **the issues in flight, across every project** (JSW-23): those with an instance whose Jira status isn't
 * their project's Done, and any with a run, an op or a landing going. Grouped: what waits on you first (a run's
 * question, a reviewer-approved issue not merged yet), then what runs, then the rest. The quiet ones (no stack and no
 * run: old worktrees whose issues never reached Done) fold into one row at the end, closed (JSW-25), so the work in
 * flight is what shows. Each row opens the issue's view. A running run's row says what it is doing, live (JSW-47: its
 * last tool call, "quiet for N min"), a run stopped on the usage limit says so and when it resets, and a resume waiting
 * for the reset when it starts. Another station's issue (JSW-46) is a row of its own with its station's badge (stale
 * when that station's copies may be behind), its card "answer on pc2", and its run's end with its cost; it opens the
 * issue's view here, which links to the station's own page. **Jobs** (JSW-63) come first, a row each while one runs,
 * waits for its plan's Run, pauses for the usage limit or stopped: its project, its title, where it is and its cost so
 * far, opening its page. **Playgrounds** (JSW-122) follow, a row each: its project, its name, its stack's state and its
 * age, opening its page; staff make a new one here (New playground: a project and a name).
 */
export default function ActiveMain() {
  const { t } = useTranslation();
  const loaded = useLoad(getActiveIssues, "active");
  const [latest, setLatest] = useState<ActiveIssues | null>(null);
  const data = latest ?? loaded.data ?? null;
  const live = data?.live ?? false;
  // The live runs' activity (JSW-47), patched in as it arrives: a heartbeat, not a reason to read the page again.
  const [activity, setActivity] = useState<Record<number, RunActivity>>({});
  useEffect(() => {
    if (!live) return;
    const hub = eventHub();
    const release = hub.wantActivity();
    const unsubscribe = hub.subscribe((event) => {
      const shown = activityOf(event);
      if (shown !== null && event.subject_type === "Run") setActivity((before) => ({ ...before, [event.subject_id]: shown }));
    });
    return () => {
      unsubscribe();
      release();
    };
  }, [live]);

  // Any project's work in flight moving says when to read again (JSW-42); a poll only while the stream is down.
  useEventRefresh(ofFamilies([...INSTANCE_FAMILIES, "station."]), () => void getActiveIssues().then(setLatest, () => undefined),
    { active: live, fallbackMs: LIVE_POLL_MS });
  // The jobs in flight (JSW-63): read again on any job's event, or a job's run's; polled, while the stream is down, as
  // long as one of them moves (its own state, not the issues': a job can run with no issue live, JSW-67).
  const [jobsVersion, setJobsVersion] = useState(0);
  const jobs = useLoad(() => listJobsIn(ACTIVE_JOB_STATES), `active-jobs:${jobsVersion}`);
  const [keptJobs, setKeptJobs] = useState<ProjectJob[]>([]);
  if (jobs.data !== undefined && jobs.data.jobs !== keptJobs) setKeptJobs(jobs.data.jobs);
  useEventRefresh((event) => ofFamilies(["job."])(event) || (!isActivity(event) && event.subject_type === "Run" && event.payload.job !== undefined),
    () => setJobsVersion((v) => v + 1), { active: keptJobs.some((j) => isJobLive(j.state)), fallbackMs: LIVE_POLL_MS });

  const staff = useIsStaff();
  const [newOpen, setNewOpen] = useState(false);
  const playgrounds = data?.playgrounds ?? [];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <ScreenHeader
        title={t("pages.active")}
        subtitle={t("active.intro")}
        actions={staff ? (
          <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setNewOpen(true)} data-testid="active-new-playground">
            {t("playgrounds.new")}
          </Button>
        ) : undefined}
      />
      {newOpen && <NewPlaygroundOnActive onClose={() => setNewOpen(false)} />}
      {data === null && loaded.error !== undefined && <InlineAlert severity="error" testId="active-error">{t("active.error")}</InlineAlert>}
      {data === null && loaded.error === undefined && <LoadingLine testId="active-loading">{t("active.loading")}</LoadingLine>}
      {keptJobs.length > 0 && <JobsGroup rows={keptJobs} />}
      {playgrounds.length > 0 && <PlaygroundsGroup rows={playgrounds} />}
      {data !== null && data.rows.length === 0 && keptJobs.length === 0 && playgrounds.length === 0 && <EmptyState testId="active-empty">{t("active.empty")}</EmptyState>}
      {data !== null &&
        GROUPS.map((group) => {
          const rows = data.rows.filter((r) => r.group === group);
          if (rows.length === 0) return null;
          return group === "quiet" ? <QuietGroup key={group} rows={rows} /> : <Group key={group} group={group} rows={rows} activity={activity} />;
        })}
    </Box>
  );
}

/** New playground from /active (JSW-122): the projects to pick from are read when it opens. */
function NewPlaygroundOnActive({ onClose }: { onClose: () => void }) {
  const projects = useLoad(listProjects, "active-new-playground-projects");
  return <NewPlaygroundDialog open onClose={onClose} projects={(projects.data ?? []).map((p) => ({ slug: p.slug, name: p.name }))} testId="active-new-playground-dialog" />;
}

/** The live playgrounds (JSW-122), a row each, opening the playground's page. */
function PlaygroundsGroup({ rows }: { rows: PlaygroundBrief[] }) {
  const { t } = useTranslation();
  const columns: DataTableColumn<PlaygroundBrief, "project" | "name" | "state" | "age">[] = [
    { id: "project", header: t("playgrounds.columns.project"), dir: "auto", render: (p) => p.project.name },
    { id: "name", header: t("playgrounds.columns.name"), dir: "ltr", render: (p) => p.name },
    {
      id: "state",
      header: t("playgrounds.columns.state"),
      render: (p) => p.last_op?.action === "make" && (p.last_op.status === "queued" || p.last_op.status === "running")
        ? <StateBadge state="running" label={t("playgrounds.making")} size="small" testId={`active-playgrounds-state-${p.id}`} />
        : <StateBadge state={STATE_BADGE[p.state]} label={t(`instances.state.${p.state}`)} size="small" testId={`active-playgrounds-state-${p.id}`} />,
    },
    { id: "age", header: t("playgrounds.columns.age"), render: (p) => <PlaygroundAge created={p.created} testId={`active-playgrounds-age-${p.id}`} /> },
  ];
  return (
    <Stack component="section" aria-labelledby="active-playgrounds-title" sx={{ gap: 1 }} data-testid="active-playgrounds">
      <Typography variant="h6" component="h2" id="active-playgrounds-title">{t("active.groups.playgrounds")}</Typography>
      <DataTable<PlaygroundBrief, "project" | "name" | "state" | "age">
        columns={columns}
        rows={rows}
        rowId={(p) => String(p.id)}
        rowLink={(p) => ({ component: RouterLink, to: playgroundPath(p.project.slug, p.id) })}
        linkTestId={(p) => `active-playgrounds-link-${p.id}`}
        emptyLabel={t("active.empty")}
        density="dense"
        stickyHeader={false}
        ariaLabel={t("active.groups.playgrounds")}
        testId="active-playgrounds-table"
      />
    </Stack>
  );
}

/** The jobs in flight (JSW-63), a row each, opening the job's page. */
function JobsGroup({ rows }: { rows: ProjectJob[] }) {
  const { t } = useTranslation();
  const columns: DataTableColumn<ProjectJob, "project" | "title" | "state" | "cost">[] = [
    { id: "project", header: t("active.columns.project"), dir: "auto", render: (j) => j.project_name },
    { id: "title", header: t("active.jobColumns.title"), dir: "auto", render: (j) => j.title },
    { id: "state", header: t("active.jobColumns.state"), render: (j) => <JobProgress job={j} testId={`active-jobs-state-${j.id}`} /> },
    { id: "cost", header: t("active.jobColumns.cost"), dir: "ltr", render: (j) => (j.cost_usd === null ? "—" : `$${j.cost_usd.toFixed(2)}`) },
  ];
  return (
    <Stack component="section" aria-labelledby="active-jobs-title" sx={{ gap: 1 }} data-testid="active-jobs">
      <Typography variant="h6" component="h2" id="active-jobs-title">{t("active.groups.jobs")}</Typography>
      <DataTable<ProjectJob, "project" | "title" | "state" | "cost">
        columns={columns}
        rows={rows}
        rowId={(j) => String(j.id)}
        rowLink={(j) => ({ component: RouterLink, to: jobPath(j.project, j.id) })}
        linkTestId={(j) => `active-jobs-link-${j.id}`}
        emptyLabel={t("active.empty")}
        density="dense"
        stickyHeader={false}
        ariaLabel={t("active.groups.jobs")}
        testId="active-jobs-table"
      />
    </Stack>
  );
}

/** The quiet issues, folded: a count on the plate, the table inside. */
function QuietGroup({ rows }: { rows: ActiveIssue[] }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <ExpandableRow
      title={t("active.quietTitle", { count: rows.length })}
      preview={t("active.quietIntro")}
      expanded={open}
      onChange={setOpen}
      headingLevel={2}
      testId="active-quiet"
    >
      {open ? <Group group="quiet" rows={rows} heading={false} /> : null}
    </ExpandableRow>
  );
}

function Group({ group, rows, heading = true, activity = {} }: { group: GroupId; rows: ActiveIssue[]; heading?: boolean; activity?: Record<number, RunActivity> }) {
  const { t, i18n } = useTranslation();
  const now = useNow(QUIET_TICK_MS);
  // The row's run's state: a limit stop says so and when it resets, never "failed" (JSW-47).
  const runStatus = (run: NonNullable<ActiveIssue["latest_run"]>) =>
    run.outcome === "limit_stopped"
      ? run.limit?.resets_at ? t("active.runLimit", { when: when(run.limit.resets_at) }) : t("active.runLimitUnknown")
      : t(`setup.runs.status.${run.status}`);
  // What the row's run says beside its state (JSW-47): a resume's wait, or what it is doing.
  const runExtra = (r: ActiveIssue): string[] => {
    const run = r.latest_run;
    if (run === null) return [];
    const at = scheduledFor(run, now);
    if (at !== null) return [t("active.runScheduled", { when: when(at) })];
    // A station's run (JSW-46): its end says its cost.
    if (r.station !== null && run.status !== "running" && run.cost_usd !== undefined && run.cost_usd !== null) {
      return [new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(run.cost_usd)];
    }
    if (run.status !== "running") return [];
    const live = run.id !== undefined ? activity[run.id] : undefined;
    const shown = live ?? (run.activity && "turns" in run.activity ? run.activity : null);
    // The backend's own reading (JSW_RUN_QUIET_MIN, from the run's last line or its start, never its time in the queue,
    // and none while it waits on a card), as of the page's last read; a line since then means it isn't quiet.
    const quiet = live === undefined ? (run.quiet_min ?? null) : null;
    return [...(shown !== null && shown.tool !== "" ? [shown.tool] : []), ...(quiet !== null ? [t("active.runQuiet", { min: quiet })] : [])];
  };
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const testId = heading ? `active-${group}` : `active-${group}-rows`;
  const columns: DataTableColumn<ActiveIssue, Column>[] = [
    {
      id: "key", header: t("active.columns.key"), dir: "ltr",
      render: (r) => (r.station === null ? r.key : (
        <Stack direction="row" sx={{ gap: 0.5, alignItems: "center", flexWrap: "wrap" }}>
          <span>{r.key}</span>
          <StationChip station={r.station} testId={`${testId}-station-${r.station.name}-${r.key}`} />
        </Stack>
      )),
    },
    {
      id: "summary",
      header: t("active.columns.summary"),
      dir: "auto",
      render: (r) => (
        <Box sx={{ maxWidth: 340, overflow: "hidden", textOverflow: "ellipsis" }} title={r.summary}>
          {r.summary || <Box component="span" sx={{ color: "text.secondary" }}>{t("active.notSynced")}</Box>}
        </Box>
      ),
    },
    { id: "project", header: t("active.columns.project"), render: (r) => <ProjectKeyChip projectKey={r.project.jira_key || r.project.slug} name={r.project.name} testId={`${testId}-project-${r.key}`} /> },
    { id: "status", header: t("active.columns.status"), render: (r) => (r.status === "" ? "—" : <IssueStatusChip status={r.status} testId={`${testId}-status-${r.key}`} />) },
    {
      id: "stack",
      header: t("active.columns.stack"),
      render: (r) =>
        r.stack === null ? (
          <Box component="span" sx={{ color: "text.secondary" }}>{t("active.noStack")}</Box>
        ) : (
          <StateBadge
            state={STATE_BADGE[r.stack.state]}
            label={r.stack.n === null ? t(`instances.state.${r.stack.state}`) : t("active.stack", { n: r.stack.n, state: t(`instances.state.${r.stack.state}`) })}
            size="small"
            testId={`${testId}-stack-${r.key}`}
          />
        ),
    },
    {
      id: "live",
      header: t("active.columns.live"),
      render: (r) =>
        r.live === "" ? "—" : (
          <StateBadge
            state={r.live === "waiting" ? "waiting" : "running"}
            label={r.live === "waiting" ? t(`issue.waitingOn.${r.waiting_on || "ask"}`, { station: r.station?.name ?? "" }) : t("issue.live.running")}
            size="small"
            testId={`${testId}-live-${r.key}`}
          />
        ),
    },
    {
      id: "merge",
      header: t("active.columns.merge"),
      render: (r) =>
        r.merge !== null && (r.merge.paused || r.merge.pairs.length > 0) ? (
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }} title={r.merge.reason || undefined}>
            <MergeConflictBadges merge={r.merge} testId={`${testId}-merge-${r.key}`} />
          </Box>
        ) : (
          "—"
        ),
    },
    {
      id: "run",
      header: t("active.columns.run"),
      render: (r) =>
        r.latest_run === null ? (
          <Box component="span" sx={{ color: "text.secondary" }}>{t("active.noRun")}</Box>
        ) : (
          <Box component="span" dir="auto" data-testid={`${testId}-run-${r.key}`}>
            {[t("active.run", { role: t(`issue.roles.${r.latest_run.kind}`), status: runStatus(r.latest_run), when: when(r.latest_run.created) }),
              ...runExtra(r)].join(" · ")}
          </Box>
        ),
    },
  ];
  return (
    <Stack component="section" {...(heading ? { "aria-labelledby": `${testId}-title` } : { "aria-label": t(`active.groups.${group}`) })} sx={{ gap: 1 }} data-testid={testId}>
      {heading && <Typography variant="h6" component="h2" id={`${testId}-title`}>{t(`active.groups.${group}`)}</Typography>}
      <DataTable<ActiveIssue, Column>
        columns={columns}
        rows={rows}
        rowId={(r) => `${r.station?.name ?? ""}:${r.project.slug}:${r.key}`}
        rowLink={(r) => ({ component: RouterLink, to: issuePath(r.key, r.kind) })}
        linkTestId={(r) => `${testId}-link-${r.key}`}
        emptyLabel={t("active.empty")}
        density="dense"
        stickyHeader={false}
        ariaLabel={t(`active.groups.${group}`)}
        testId={`${testId}-table`}
      />
    </Stack>
  );
}
