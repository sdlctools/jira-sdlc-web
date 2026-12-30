import { useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { AppEvent } from "../../api/events";
import { whoText } from "./whoText";
import { getIssueTimeline, type TimelineEntry, type TimelinePage, type TimelineRun } from "../../api/timeline";
import { InlineAlert } from "../../design-system/components/feedback";
import { StatusTimeline, type StatusTimelineItem, type StatusTimelineState } from "../../design-system/components/lists";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { RunActivityLine } from "../projects/RunActivity";
import { limitLabel } from "../projects/runActivityState";
import { ISSUE_TIMELINE_PAGE, useTimelineFeed } from "./timelineFeed";

/** The issue view's tab where a run of each kind is shown: a convert run (JSW-123) is the run that made the issue. */
const RUN_TAB = { executor: "executor", reviewer: "reviewer", assigner: "assigner", convert: "assigner", qa: "qa" } as const;

const QA_OUTCOMES = new Set<string>(["qa_passed", "qa_failed", "qa_incomplete", "qa_not_needed"]);

function useFormats() {
  const { t, i18n } = useTranslation();
  return {
    t,
    when: (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)),
    usd: (n: number) => new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(n),
  };
}

function runState(run: TimelineRun): StatusTimelineState {
  if (run.status === "running") return "running";
  if (run.status === "queued") return "waiting";
  if (run.interrupted === "limit" || run.interrupted === "full" || run.status === "cancelled") return "warning";
  if (run.status === "failed") return "failed";
  if (run.outcome === "changes_requested" || run.outcome === "not_resolved") return "warning";
  // A QA run (JSW-51) that found a failure, or couldn't check every case: worth a look, as a review's changes are.
  if (run.outcome === "qa_failed" || run.outcome === "qa_incomplete") return "warning";
  return "done";
}

const LANDING_STATE: Record<string, StatusTimelineState> = {
  queued: "waiting", running: "running", done: "done", failed: "failed", cancelled: "warning", paused: "warning", resumed: "done",
};
const RESOLUTION_STATE: Record<string, StatusTimelineState> = {
  resolving: "running", reviewing: "running", approved: "done", failed: "failed", abandoned: "warning",
};

/** The run's own words: its role and id, what it revises or resumes, its status unless it ended done. */
function runLabel(run: TimelineRun, t: TFunction, when: (v: string) => string): string {
  const parts = [t(`timeline.run.${run.role}`, { id: run.run })];
  if (run.revises !== null) parts.push(t(run.limit_resume ? "timeline.run.resumes" : run.continues === true ? "timeline.run.continues" : "timeline.run.revises", { id: run.revises }));
  if (run.interrupted === "limit") parts.push(limitLabel(run, when, t));
  else if (run.interrupted === "full") parts.push(t("setup.runs.contextLimit.reached"));
  else if (run.interrupted === "lost") parts.push(t("timeline.run.lost"));
  else if (run.interrupted === "cancelled") parts.push(run.cancelled_by ? t("timeline.run.cancelledBy", { name: run.cancelled_by }) : t("timeline.run.status.cancelled"));
  else if (run.interrupted === "copied") parts.push(t("timeline.run.copied"));
  else if (run.outcome === "approved") parts.push(t("timeline.run.approved"));
  else if (run.outcome === "changes_requested") parts.push(t("timeline.run.changesRequested"));
  else if (QA_OUTCOMES.has(run.outcome)) parts.push(t(`timeline.run.qa_outcome.${run.outcome}`));
  else if (run.status !== "done") parts.push(t(`timeline.run.status.${run.status}`));
  return parts.join(" · ");
}

function label(entry: TimelineEntry, t: TFunction, when: (v: string) => string): string {
  switch (entry.kind) {
    case "run":
      return runLabel(entry.detail, t, when);
    case "landing": {
      const d = entry.detail;
      const parts = [t("timeline.landing.title", { id: d.landing })];
      if (d.policy !== null) parts.push(t("timeline.landing.policy", { policy: d.policy.policy }));
      if (d.resumes !== null) parts.push(t("timeline.landing.resumes", { id: d.resumes }));
      parts.push(d.lost ? t("timeline.landing.lost") : t(`timeline.landing.status.${d.status}`, { defaultValue: d.status }));
      return parts.join(" · ");
    }
    case "resolution":
      return `${t(`timeline.resolution.${entry.detail.by}`, { id: entry.detail.resolution })} · ${t(`timeline.resolution.status.${entry.detail.status}`)}`;
    case "paused":
      return t("timeline.paused");
    case "merged_outside":
      return t("timeline.mergedOutside");
    case "wiped":
      return t("timeline.wiped", { n: entry.detail.n ?? "?" });
    case "gone":
      return t("timeline.gone");
    case "backlog_item":
      return t("timeline.backlogItem", { id: entry.detail.item, title: entry.detail.title });
    case "backlog_request":
      return t("timeline.backlogRequest", { id: entry.detail.request, title: entry.detail.title });
    case "approved":
      return t("timeline.approved");
    case "edited":
      return t("timeline.edited", { fields: entry.detail.fields.join(", ") });
    case "status": {
      const d = entry.detail;
      return d.from === "" ? t("timeline.status.created", { to: d.to }) : t(d.done ? "timeline.status.done" : "timeline.status.moved", { from: d.from, to: d.to });
    }
  }
}

function state(entry: TimelineEntry): StatusTimelineState {
  switch (entry.kind) {
    case "run":
      return runState(entry.detail);
    case "landing":
      return LANDING_STATE[entry.detail.status] ?? "done";
    case "resolution":
      return RESOLUTION_STATE[entry.detail.status] ?? "done";
    case "paused":
      return "warning";
    default:
      return "done";
  }
}

/** The PR's short name (`owner/repo#4`) from its URL. */
const prName = (url: string) => url.replace(/^https:\/\/github\.com\//, "").replace("/pull/", "#");

function ExternalLinks({ urls, testId }: { urls: string[]; testId: string }) {
  if (urls.length === 0) return null;
  return (
    <Box component="span" sx={{ display: "inline-flex", gap: 1, flexWrap: "wrap" }} data-testid={testId}>
      {urls.map((url) => (
        <Link key={url} href={url} target="_blank" rel="noreferrer" dir="ltr">{prName(url)}</Link>
      ))}
    </Box>
  );
}

function AppLink({ to, children, testId }: { to: string; children: ReactNode; testId: string }) {
  return <Link component={RouterLink} to={to} data-testid={testId}>{children}</Link>;
}

/** Under an entry: when, which issue (on a project's timeline), who, where, its cost; then what it said and its links. */
function Detail({ entry, showIssue, slug, testId }: { entry: TimelineEntry; showIssue: boolean; slug: string; testId: string }) {
  const { t, when, usd } = useFormats();
  const key = entry.issue_keys[0] ?? "";
  const meta: ReactNode[] = [<span key="at" dir="ltr">{when(entry.at)}</span>];
  if (showIssue) {
    for (const k of entry.issue_keys) {
      meta.push(<AppLink key={`issue-${k}`} to={`/issues/${k}/timeline`} testId={`${testId}-issue-${k}`}><span dir="ltr">{k}</span></AppLink>);
    }
  }
  const who = whoText(entry.who, t);
  if (who !== "") meta.push(<span key="who" dir="auto" data-testid={`${testId}-who`}>{who}</span>);
  if (entry.station !== null) {
    meta.push(<span key="station" data-testid={`${testId}-station`}>{entry.station === "hub" ? t("timeline.onHub") : t("timeline.onStation", { station: entry.station })}</span>);
  }
  if (entry.kind === "run" && entry.detail.status !== "queued" && entry.detail.status !== "running") {
    meta.push(
      <span key="cost" data-testid={`${testId}-cost`}>{entry.cost_usd === null ? t("timeline.costUnknown") : usd(entry.cost_usd)}</span>,
    );
  }

  let said = "";
  let links: ReactNode = null;
  let extra: ReactNode = null;
  if (entry.kind === "run") {
    const run = entry.detail;
    said = run.marker || (run.status === "failed" && run.interrupted === "" ? run.error : "");
    const prs = [...new Set([...run.prs.map((p) => p.url), ...(run.pr_url ? [run.pr_url] : [])])];
    const runKey = run.issue_key || key;
    links = (
      <>
        {runKey !== "" && <AppLink to={`/issues/${runKey}/${RUN_TAB[run.kind]}`} testId={`${testId}-open`}>{t("timeline.openRun")}</AppLink>}
        <ExternalLinks urls={prs} testId={`${testId}-prs`} />
      </>
    );
    if (run.status === "running") extra = <RunActivityLine run={run} testId={`${testId}-activity`} />;
    else if (run.status === "queued" && run.not_before !== null) extra = <span data-testid={`${testId}-not-before`}>{t("timeline.run.notBefore", { when: when(run.not_before) })}</span>;
  } else if (entry.kind === "landing") {
    const d = entry.detail;
    said = d.error;
    links = (
      <>
        {key !== "" && <AppLink to={`/issues/${key}/landing`} testId={`${testId}-open`}>{t("timeline.openLanding")}</AppLink>}
        <ExternalLinks urls={d.merged} testId={`${testId}-merged`} />
      </>
    );
    if (d.steps.length > 0) {
      extra = (
        <Box component="ol" sx={{ m: 0, paddingInlineStart: 2.5 }} data-testid={`${testId}-steps`}>
          {d.steps.map((step, i) => (
            <li key={i} data-ok={step.ok}>
              <span dir="ltr">{step.step}</span>
              {" — "}
              <span dir="auto">{step.detail || t(step.ok ? "timeline.landing.stepOk" : "timeline.landing.stepFailed")}</span>
              {step.at !== null && <>{" · "}<span dir="ltr">{when(step.at)}</span></>}
            </li>
          ))}
        </Box>
      );
    }
  } else if (entry.kind === "resolution") {
    said = entry.detail.error || entry.detail.conflict;
  } else if (entry.kind === "paused") {
    said = entry.detail.reason ?? "";
    if (key !== "") links = <AppLink to={`/issues/${key}/landing`} testId={`${testId}-open`}>{t("timeline.openLanding")}</AppLink>;
  } else if (entry.kind === "backlog_item" || entry.kind === "backlog_request") {
    links = <AppLink to={`/projects/${slug}/backlog`} testId={`${testId}-open`}>{t("timeline.openBacklog")}</AppLink>;
  } else if ((entry.kind === "approved" || entry.kind === "edited") && key !== "") {
    links = <AppLink to={`/issues/${key}/description`} testId={`${testId}-open`}>{t("timeline.openDescription")}</AppLink>;
  }

  return (
    <Stack sx={{ gap: 0.5 }} data-testid={testId}>
      <Box component="span" sx={{ display: "flex", gap: 1, flexWrap: "wrap", alignItems: "baseline" }} data-testid={`${testId}-meta`}>
        {meta.flatMap((part, i) => (i === 0 ? [part] : [<span key={`sep-${i}`} aria-hidden>·</span>, part]))}
        {links}
      </Box>
      {said !== "" && <Box component="span" dir="auto" sx={{ color: "text.primary" }} data-testid={`${testId}-said`}>{said}</Box>}
      {extra}
    </Stack>
  );
}

type TimelineListProps = {
  entries: readonly TimelineEntry[];
  /** The project's timeline: each entry names its issue(s). */
  showIssue: boolean;
  /** The project: the backlog's link. */
  slug: string;
  testId: string;
};

/** The entries as a timeline, in the order given: each one's step, its state, and its detail (`Detail`). */
export function TimelineList({ entries, showIssue, slug, testId }: TimelineListProps) {
  const { t, when } = useFormats();
  const items: StatusTimelineItem[] = entries.map((entry) => ({
    id: entry.id.replace(/:/g, "-"),
    label: <span dir="auto">{label(entry, t, when)}</span>,
    state: state(entry),
    detail: <Detail entry={entry} showIssue={showIssue} slug={slug} testId={`${testId}-${entry.id.replace(/:/g, "-")}-detail`} />,
  }));
  return (
    <StatusTimeline
      items={items}
      stateLabels={{
        done: t("timeline.state.done"), running: t("timeline.state.running"), failed: t("timeline.state.failed"),
        warning: t("timeline.state.warning"), waiting: t("timeline.state.waiting"),
      }}
      ariaLabel={t("timeline.ariaLabel")}
      testId={testId}
    />
  );
}

/** An event of an assigner run (or a convert run, JSW-123) on the timeline (its own, its ask's, its activity): its
 * `issue_key` is blank until it ends (an assigner plans several issues), so the issue's filter alone would miss it. */
function ofAssignerRun(event: AppEvent, shown: TimelinePage | undefined): boolean {
  const id = event.subject_type === "Run" ? event.subject_id : event.type.startsWith("ask.") ? Number(event.payload.run) : NaN;
  return shown?.results.some((e) => e.kind === "run" && (e.detail.kind === "assigner" || e.detail.kind === "convert") && e.detail.run === id) ?? false;
}

/**
 * **The issue's timeline** (`/issues/:key/timeline`, JSW-48): every recorded step from the request to Done, newest
 * last, read newest first a page at a time ("Show earlier steps"), live through the issue's events.
 */
export function IssueTimelineTab({ issueKey, slug }: { issueKey: string; slug: string }) {
  const { t } = useTranslation();
  const [limit, setLimit] = useState(ISSUE_TIMELINE_PAGE);
  const feed = useTimelineFeed(
    () => getIssueTimeline(issueKey, { limit }),
    `timeline:${issueKey}:${limit}`,
    (event, shown) => event.issue_key === issueKey || (event.project_slug === slug && (event.type.startsWith("backlog_") || ofAssignerRun(event, shown))),
  );
  if (feed.error !== undefined) return <InlineAlert severity="error" testId="issue-timeline-error">{t("timeline.error")}</InlineAlert>;
  if (feed.page === undefined) return <LoadingLine testId="issue-timeline-loading">{t("timeline.loading")}</LoadingLine>;
  const page = feed.page;
  return (
    <Stack sx={{ gap: 2 }} data-testid="issue-timeline">
      <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("timeline.hint")}</Typography>
      {page.results.length === 0 ? (
        <EmptyState testId="issue-timeline-empty">{t("timeline.empty")}</EmptyState>
      ) : (
        <>
          {page.next !== null && (
            <Box>
              <Button variant="text" onClick={() => setLimit((n) => n + ISSUE_TIMELINE_PAGE)} data-testid="issue-timeline-earlier">{t("timeline.earlier")}</Button>
            </Box>
          )}
          <TimelineList entries={[...page.results].reverse()} showIssue={false} slug={slug} testId="issue-timeline-list" />
        </>
      )}
    </Stack>
  );
}
