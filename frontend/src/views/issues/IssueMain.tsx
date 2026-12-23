import { useState, type ReactNode } from "react";
import { Link as RouterLink, Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";

import { ApiError } from "../../api/client";
import { isActivity } from "../../api/events";
import type { SetupRun } from "../../api/setup";
import type { Instance, IssueInstance, IssueWork, Landing } from "../../api/types";
import { getIssueWork } from "../../api/workspace";
import { issuePath } from "../../lib/workspace/issuePath";
import { IssueStatusChip, ProjectKeyChip } from "../../blocks/status";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SelectField } from "../../design-system/components/forms";
import { ExpandableRow, KeyValueList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { PanelTabs } from "../../design-system/components/tabs";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import AssignerPanel from "../projects/AssignerPanel";
import ConvertPanel from "../projects/ConvertPanel";
import ExecutorRunPanel from "../projects/ExecutorRunPanel";
import InstanceStack from "../projects/InstanceStack";
import { KeptTalk } from "../projects/PlaygroundTalk";
import { isKept, type When } from "../projects/instanceState";
import KeptInstance from "../projects/KeptInstance";
import { LANDING_BADGE } from "../projects/landingState";
import IssueReviewPanel from "../projects/IssueReviewPanel";
import MergePanel, { LandingLine } from "../projects/MergePanel";
import { runBadge } from "../projects/runActivityState";
import { MergeConflictBadges } from "../shared/MergeConflicts";
import MergePolicyPanel from "../shared/MergePolicyPanel";
import QaPolicyPanel from "../shared/QaPolicyPanel";
import ResolveGrantPanel from "../shared/ResolveGrantPanel";
import ToolRulesPanel from "../shared/ToolRulesPanel";
import QaRunPanel from "../projects/QaRunPanel";
import ReviewerRunPanel from "../projects/ReviewerRunPanel";
import { isLive } from "../projects/useSetupRun";
import ConversationsTable from "../shared/ConversationsTable";
import RunNumbers from "../shared/RunNumbers";
import RequestTeam from "../shared/RequestTeam";
import { fromSetupRun } from "../shared/runNumbers";
import { browseUrl } from "../shared/issueRows";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";
import InstanceCopyHint from "../shared/InstanceCopyHint";
import IssueStages from "./IssueStages";
import QaStateLine from "./QaState";
import StationRuns from "../shared/StationRuns";
import { stationWaiting } from "../shared/stationWaiting";
import { IssueTimelineTab } from "./Timeline";

const TABS = ["overview", "description", "assigner", "executor", "qa", "reviewer", "stack", "landing", "timeline", "conversations"] as const;
type Tab = (typeof TABS)[number];

/** The instance the Stack and Landing tabs show: the read gave it the fields that read git. */
const asInstance = (i: IssueInstance): Instance => ({ ...i, behind: i.behind ?? [], landing_refusal: i.landing_refusal ?? "" });

/**
 * `/issues/:key/:tab?` — **an issue's own view** (JSW-23): the issue, not its project, at the center of its work. Its
 * runs are found by its key, with or without an instance, so a wiped worktree's runs, transcripts and PRs stay
 * readable. Tabs: its Jira fields and history, its description (the review screen's, JSW-17), the assigner run that
 * created it, its executor, QA (JSW-51) and reviewer runs, its instance's stack, its landing, its timeline (every recorded step,
 * JSW-48) and its synced conversations. Under its title, on every tab, its stages (JSW-57): done, now, still to come. Every
 * write goes through the project's own endpoints; without an instance the actions that need one are off, and say why.
 * A wiped or gone instance (JSW-26) is listed after the live one, its Stack tab its record, read only.
 * The issue's events make it read again; while something is going and the event stream is down, it asks every few
 * seconds. Other stations' runs of the issue (JSW-46) show under the hub's own in each role's tab, read only with their
 * station's badge ("answer on pc2" for an open card there), copied as their stations' outboxes move.
 */
export default function IssueMain() {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const { key = "", tab } = useParams();
  usePageTitle(key || undefined);
  const loaded = useLoad(() => getIssueWork(key), `issue-work:${key}`);
  // A newer answer (a poll, an action's reload, another instance picked), kept only for this issue.
  const [latest, setLatest] = useState<{ key: string; picked: number | undefined; data: IssueWork } | null>(null);
  const work = latest?.key === key ? latest.data : loaded.data;
  const picked = latest?.key === key ? latest.picked : undefined;

  const read = (instance: number | undefined) =>
    getIssueWork(key, instance).then((data) => setLatest({ key, picked: instance, data }), () => undefined);
  const reload = () => void read(picked);
  const polling = work !== undefined && (work.running || work.waiting_on === "ask");

  // The issue's events (and its project's instance reads) say when to read again (JSW-42); a poll only while the stream
  // is down and something of the issue is going. Never a run's activity: its panel patches that beat in (JSW-67). A
  // station's pull changing state only when one of the issue's runs is that station's (its badge says stale).
  const slugOfWork = work?.project.slug;
  const stations = new Set((work?.station_runs ?? []).map((r) => r.station.name));
  useEventRefresh(
    (event) => !isActivity(event) && (event.issue_key === key
      || (event.type === "station.pull_state" && stations.has(String(event.payload.name)))
      || (event.type === "instances.refreshed" && event.project_slug === slugOfWork)),
    () => void read(picked),
    { active: polling, fallbackMs: LIVE_POLL_MS },
  );

  if (tab !== undefined && !(TABS as readonly string[]).includes(tab)) return <Navigate to={`/issues/${key}`} replace />;
  if (work === undefined && loaded.loading) return <LoadingLine testId="issue-loading">{t("issue.loading")}</LoadingLine>;
  if (work === undefined) {
    const missing = loaded.error instanceof ApiError && loaded.error.status === 404;
    return <InlineAlert severity={missing ? "warning" : "error"} testId="issue-error">{missing ? t("issue.notFound", { key }) : t("issue.error")}</InlineAlert>;
  }
  // An Epic is never a work issue (JSW-96): no stages, no Approve, no branch; its page is the epic's, whatever the tab.
  if (work.issue?.kind === "epic") return <Navigate to={issuePath(key, "epic")} replace />;

  const current: Tab = (tab as Tab | undefined) ?? "overview";
  const when: When = (v) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const raw = work.instances.find((i) => i.id === work.shown) ?? null;
  const shown = raw === null ? null : asInstance(raw);
  // A wiped or gone instance (JSW-26) is its record only: the runs and the merge act through a live one.
  const workable = shown !== null && !isKept(shown) ? shown : null;
  const jira = browseUrl(work.project, key);
  const slug = work.project.slug;
  const summary = work.issue?.summary ?? "";
  const noInstance = workable === null ? t("issue.noInstance") : "";
  const stationRuns = work.station_runs ?? [];
  const ofKind = (kind: string) => stationRuns.filter((r) => r.kind === kind);
  const remoteWaiting = stationRuns.find(stationWaiting);

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, minHeight: 0 }}>
      <ScreenHeader
        title={key}
        subtitle={summary !== "" ? <span dir="auto" data-testid="issue-summary">{summary}</span> : t("issue.notSynced")}
        actions={
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
            <RouterLink to={`/projects/${slug}`} aria-label={work.project.name} data-testid="issue-project-link">
              <ProjectKeyChip projectKey={work.project.jira_key || slug} name={work.project.name} testId="issue-project" />
            </RouterLink>
            {work.issue !== null && <IssueStatusChip status={work.issue.status} testId="issue-status" />}
            {work.live !== "" && (
              <StateBadge
                state={work.live === "waiting" ? "waiting" : "running"}
                label={work.live === "waiting" ? t(`issue.waitingOn.${work.waiting_on || "ask"}`) : t("issue.live.running")}
                testId="issue-live"
              />
            )}
            {remoteWaiting !== undefined && (
              <StateBadge state="waiting" label={t("issue.waitingOn.station", { station: remoteWaiting.station.name })} testId="issue-station-waiting" />
            )}
            {/* The pause shows as the live badge ("Paused: merge conflict"); the other issues it conflicts with beside it. */}
            {workable !== null && workable.merge !== undefined && (
              <MergeConflictBadges merge={{ ...workable.merge, paused: false }} testId="issue-merge-conflicts" />
            )}
            {work.story && (
              <Button variant="outlined" component={RouterLink} to={`/stories/${key}`} data-testid="issue-story-link">
                {t("issue.storyPage")}
              </Button>
            )}
            {jira !== undefined && (
              <Button variant="outlined" href={jira} target="_blank" rel="noreferrer" endIcon={<OpenInNewRoundedIcon />} data-testid="issue-jira">
                {t("issue.openInJira")}
              </Button>
            )}
          </Stack>
        }
      />
      {/* Its stages, on every tab (JSW-57): part of the same read, so they refresh with the rest. */}
      <IssueStages work={work} when={when} testId="issue-stages" />
      {/* An instance never writes to the real world (JSW-126): the issue's actions show disabled, the main app linked. */}
      <InstanceCopyHint reason={work.read_only} path={`/issues/${key}`} testId="issue-copy-hint" />
      <PanelTabs
        tabs={TABS.map((id) => ({ id, label: t(`issue.tabs.${id}`), link: { component: RouterLink, to: id === "overview" ? `/issues/${key}` : `/issues/${key}/${id}` } }))}
        value={current}
        fullWidth={false}
        ariaLabel={t("issue.tabsLabel")}
        testId="issue-tabs"
      />
      {current === "overview" && <OverviewTab work={work} when={when} />}
      {current === "description" && <IssueReviewPanel key={`${slug}:${key}`} slug={slug} issueKey={key} />}
      {current === "assigner" && <AssignerTab work={work} staff={staff} onChanged={reload} />}
      {current === "assigner" && <StationRuns runs={[...ofKind("assigner"), ...ofKind("convert")]} testId="issue-assigner-stations" />}
      {current === "executor" && (
        <RunsTab
          runs={work.runs.executor}
          noInstance={noInstance}
          testId="issue-executor"
          render={(run, own, testId, heading) => (
            <ExecutorRunPanel
              key={`${run?.id ?? "none"}:${own}`}
              slug={slug}
              issueKey={key}
              instance={own ? workable : null}
              latest={run}
              staff={staff}
              readOnly={!own}
              heading={heading}
              onChanged={reload}
              headingLevel="h3"
              testId={testId}
            />
          )}
        />
      )}
      {current === "executor" && <StationRuns runs={ofKind("executor")} testId="issue-executor-stations" />}
      {current === "qa" && (
        <Stack sx={{ gap: 2 }}>
          {/* A QA button pressed on an instance is never the real one (JSW-126): said here, with the main app's QA tab. */}
          <InstanceCopyHint reason={work.read_only} kind="qa" path={`/issues/${key}/qa`} testId="issue-qa-copy-hint" />
          {work.qa !== undefined && <QaStateLine qa={work.qa} withHold testId="issue-qa-state" />}
          <RunsTab
            runs={work.runs.qa ?? []}
            noInstance={noInstance}
            testId="issue-qa"
            render={(run, own, testId, heading) => (
              <QaRunPanel
                key={`${run?.id ?? "none"}:${own}`}
                slug={slug}
                issueKey={key}
                instance={own ? workable : null}
                latest={run}
                staff={staff}
                readOnly={!own}
                heading={heading}
                onChanged={reload}
                headingLevel="h3"
                testId={testId}
              />
            )}
          />
        </Stack>
      )}
      {current === "qa" && <StationRuns runs={ofKind("qa")} testId="issue-qa-stations" />}
      {current === "reviewer" && work.qa?.hold && (
        <InlineAlert severity="warning" title={t("qa.state.holdTitle")} testId="issue-reviewer-qa-hold">
          <span dir="auto">{work.qa.hold}</span>
        </InlineAlert>
      )}
      {current === "reviewer" && (
        <RunsTab
          runs={work.runs.reviewer}
          noInstance={noInstance}
          testId="issue-reviewer"
          render={(run, own, testId, heading) => (
            <ReviewerRunPanel
              key={`${run?.id ?? "none"}:${own}`}
              slug={slug}
              issueKey={key}
              instance={own ? workable : null}
              latest={run}
              staff={staff}
              readOnly={!own}
              heading={heading}
              onChanged={reload}
              headingLevel="h3"
              testId={testId}
            />
          )}
        />
      )}
      {current === "reviewer" && <StationRuns runs={ofKind("reviewer")} testId="issue-reviewer-stations" />}
      {current === "stack" && (
        <Box data-testid="issue-stack">
          {shown === null ? (
            <InlineAlert severity="info" testId="issue-stack-none">{t("issue.noInstance")}</InlineAlert>
          ) : (
            <Stack sx={{ gap: 2 }}>
              <InstancePicker work={work} onPick={(id) => void read(id)} />
              {isKept(shown) ? (
                <KeptInstance key={shown.id} slug={slug} instance={shown} when={when} testId="issue-stack-kept" />
              ) : (
                <InstanceStack key={shown.id} slug={slug} instance={shown} staff={staff} when={when} onChanged={reload} testId="issue-stack-instance" />
              )}
              {/* A playground converted to this issue (JSW-123) keeps its chat (JSW-124) and its subagents: read here, never sent to. */}
              {(shown.chat_turns ?? 0) + (shown.linked_agents ?? 0) > 0 && (
                <KeptTalk key={`chat-${shown.id}`} slug={slug} instanceId={shown.id} staff={staff} headingLevel="h3" testId="issue-stack-chat" />
              )}
            </Stack>
          )}
        </Box>
      )}
      {current === "landing" && (
        <Stack sx={{ gap: 2 }} data-testid="issue-landing">
          {workable === null && <InlineAlert severity="info" testId="issue-landing-none">{t("issue.noInstance")}</InlineAlert>}
          {shown !== null && <InstancePicker work={work} onPick={(id) => void read(id)} />}
          <MergePanel
            key={shown?.id ?? "none"}
            slug={slug}
            issueKey={key}
            instance={workable}
            landing={work.landings[0] ?? null}
            review={work.runs.reviewer[0] ?? null}
            lastRun={work.runs.executor[0] ?? null}
            noInstance={t("issue.noInstanceMerge")}
            staff={staff}
            open
            when={when}
            onChanged={reload}
            testId="issue-merge"
          />
          {/* The issue's own answer to the merge-conflict question (JSW-33). Read again when the grant in force changes:
              "…and for the rest of this issue" sets it from the card. */}
          <ResolveGrantPanel
            key={`${key}:${workable?.merge?.grant?.id ?? 0}`}
            slug={slug}
            issueKey={key}
            staff={staff}
            onChanged={reload}
            testId="issue-grants"
          />
          {/* Who merges this issue into the base (JSW-44): its own setting, over the project's. */}
          <MergePolicyPanel key={`merge-policy:${key}`} slug={slug} issueKey={key} staff={staff} testId="issue-merge-policy" />
          {/* Whether QA runs after this issue's executor, and whether its reviewer waits for it (JSW-51): over the project's. */}
          <QaPolicyPanel key={`qa-policy:${key}`} slug={slug} issueKey={key} staff={staff} testId="issue-qa-policy" />
          {/* The tools this issue's runs may use without asking, beyond the project's (JSW-38). */}
          <ToolRulesPanel key={`rules:${key}`} slug={slug} issueKey={key} staff={staff} testId="issue-tool-rules" />
          {work.landings.length > 1 && (
            <Box>
              <Typography variant="subtitle2" component="h3" sx={{ mb: 1 }}>{t("issue.earlierLandings")}</Typography>
              <Stack sx={{ gap: 1 }}>
                {work.landings.slice(1).map((landing) => (
                  <EarlierLanding key={landing.id} landing={landing} when={when} testId={`issue-landing-${landing.id}`} />
                ))}
              </Stack>
            </Box>
          )}
        </Stack>
      )}
      {current === "timeline" && <IssueTimelineTab key={key} issueKey={key} slug={slug} />}
      {current === "conversations" && (
        <ConversationsTable slug={slug} rows={work.conversations} ariaLabel={t("issue.tabs.conversations")} testId="issue-conversations" />
      )}
    </Box>
  );
}

/** The issue's Jira fields and status history, where its work lives, its pull requests, what its runs cost, and the
 * backlog request it was planned from with its team (JSW-61). */
function OverviewTab({ work, when }: { work: IssueWork; when: When }) {
  const { t } = useTranslation();
  const issue = work.issue;
  const date = (v: string) => (v === "" || Number.isNaN(Date.parse(v)) ? v || "—" : when(v));
  const cost = work.cost;
  // The backlog request it was planned from, and its team (JSW-61).
  const request = work.request;
  const costText =
    cost.runs === 0 ? t("issue.costNoRuns")
      : cost.usd === null ? t("issue.costUnmeasured")
        : <CostLine usd={cost.usd} measured={cost.measured} runs={cost.runs} />;
  return (
    <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" } }} data-testid="issue-overview">
      <Box>
        <Typography variant="h6" component="h2" sx={{ mb: 1 }}>{t("issue.jiraTitle")}</Typography>
        {issue === null ? (
          <Typography sx={{ color: "text.secondary" }} data-testid="issue-not-synced">{t("issue.notSynced")}</Typography>
        ) : (
          <KeyValueList
            testId="issue-fields"
            rows={[
              { id: "type", label: t("issue.fields.type"), value: issue.type || "—", dir: "auto" },
              { id: "status", label: t("issue.fields.status"), value: issue.status || "—", dir: "auto" },
              { id: "assignee", label: t("issue.fields.assignee"), value: issue.assignee || "—", dir: "auto" },
              { id: "priority", label: t("issue.fields.priority"), value: issue.priority || "—", dir: "auto" },
              {
                id: "parent",
                label: t("issue.fields.parent"),
                value: issue.parent_key ? <RouterLink to={issuePath(issue.parent_key, work.parent_kind)} data-testid="issue-parent">{issue.parent_key}</RouterLink> : "—",
                dir: "ltr",
              },
              {
                id: "subtasks",
                label: t("issue.fields.subtasks"),
                value: work.subtasks.length === 0 ? t("issue.none") : (
                  <Stack component="span" sx={{ gap: 0.5 }}>
                    {work.subtasks.map((sub) => (
                      <span key={sub.key}>
                        <RouterLink to={`/issues/${sub.key}`} data-testid={`issue-subtask-${sub.key}`}><span dir="ltr">{sub.key}</span></RouterLink>{" "}
                        <span dir="auto">{sub.summary}</span> · <span dir="auto">{sub.status}</span>
                      </span>
                    ))}
                  </Stack>
                ),
              },
              { id: "created", label: t("issue.fields.created"), value: date(issue.created), dir: "ltr" },
              { id: "updated", label: t("issue.fields.updated"), value: date(issue.updated), dir: "ltr" },
            ]}
          />
        )}
        <Typography variant="subtitle1" component="h3" sx={{ mt: 2, mb: 1 }}>{t("issue.historyTitle")}</Typography>
        {issue === null || issue.status_changes.length === 0 ? (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="issue-history-empty">{t("issue.historyEmpty")}</Typography>
        ) : (
          <Box component="ol" sx={{ m: 0, paddingInlineStart: 3 }} data-testid="issue-history">
            {issue.status_changes.map((change, i) => (
              <li key={i}>
                <span dir="auto">{change.from_status === "" ? t("issue.created", { to: change.to_status }) : t("issue.change", { from: change.from_status, to: change.to_status })}</span>
                {" · "}
                <Box component="span" dir="ltr" sx={{ color: "text.secondary" }}>{date(change.at)}</Box>
              </li>
            ))}
          </Box>
        )}
      </Box>
      <Box>
        <Typography variant="h6" component="h2" sx={{ mb: 1 }}>{t("issue.workTitle")}</Typography>
        <KeyValueList
          testId="issue-work"
          rows={[
            { id: "branch", label: t("issue.fields.branch"), value: work.where.branch || "—", dir: "ltr" },
            { id: "worktree", label: t("issue.fields.worktree"), value: work.where.worktree || "—", dir: "ltr" },
            {
              id: "prs",
              label: t("issue.fields.prs"),
              value: work.prs.length === 0 ? t("issue.noPrs") : (
                <Stack component="span" sx={{ gap: 0.5 }}>
                  {work.prs.map((url) => (
                    <Link key={url} href={url} target="_blank" rel="noreferrer" dir="ltr">{url.replace(/^https:\/\/github\.com\//, "")}</Link>
                  ))}
                </Stack>
              ),
            },
            { id: "cost", label: t("issue.fields.cost"), value: costText },
            ...(request == null ? [] : [
              {
                id: "request",
                label: t("issue.fields.request"),
                value: (
                  <RouterLink to={`/projects/${request.project}/backlog?request=${request.id}`} data-testid="issue-request-link">
                    <span dir="auto">{request.title}</span>
                  </RouterLink>
                ),
              },
              { id: "team", label: t("issue.fields.team"), value: <RequestTeam team={request.team} changes={request.team_changes} testId="issue-request-team" /> },
            ]),
            ...(work.qa !== undefined ? [{ id: "qa", label: t("issue.fields.qa"), value: <QaStateLine qa={work.qa} testId="issue-overview-qa" /> }] : []),
          ]}
        />
      </Box>
    </Box>
  );
}

function CostLine({ usd, measured, runs }: { usd: number; measured: number; runs: number }) {
  const { t, i18n } = useTranslation();
  const cost = new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(usd);
  return <span data-testid="issue-cost">{t(measured === runs ? "issue.cost" : "issue.costPartial", { cost, measured, runs })}</span>;
}

/** The assigner run that created the issue (normally one), as the executor's and the reviewer's are shown: a row each. */
function AssignerTab({ work, staff, onChanged }: { work: IssueWork; staff: boolean; onChanged: () => void }) {
  const { t } = useTranslation();
  if (work.runs.assigner.length === 0) return <Typography sx={{ color: "text.secondary" }} data-testid="issue-assigner-none">{t("issue.noAssigner", { key: work.key })}</Typography>;
  return (
    <Stack sx={{ gap: 2 }} data-testid="issue-assigner">
      <RunRows
        runs={work.runs.assigner}
        testId="issue-assigner"
        render={(run, own, testId) => run.kind === "convert" ? (
          // A converted playground (JSW-123): the run that made the issue, read only (it converts nothing again).
          <ConvertPanel
            key={`${run.id}:${own}`}
            slug={work.project.slug}
            instanceId={run.instance ?? 0}
            initial={run}
            staff={staff}
            readOnly
            heading={false}
            onChanged={onChanged}
            testId={testId}
          />
        ) : (
          <AssignerPanel
            key={`${run.id}:${own}`}
            slug={work.project.slug}
            initial={run}
            staff={staff}
            readOnly={!own}
            heading={false}
            startable={false}
            issuePath={(key) => `/issues/${key}`}
            onChanged={onChanged}
            testId={testId}
          />
        )}
      />
    </Stack>
  );
}

type RunsTabProps = {
  runs: SetupRun[];
  /** Why runs can't start here: no instance ("" when there is one). */
  noInstance: string;
  /** The panel for a run: `own` is the latest, run from here (with no run yet, `null`: its panel starts the first); an
   * earlier one is read only. `heading` is false inside a row, which names the run. */
  render: (run: SetupRun | null, own: boolean, testId: string, heading: boolean) => ReactNode;
  testId: string;
};

/** A role's runs on the issue, each the same row, newest first; the latest's panel runs, revises, stops and answers. */
function RunsTab({ runs, noInstance, render, testId }: RunsTabProps) {
  const { t } = useTranslation();
  return (
    <Stack sx={{ gap: 2 }} data-testid={testId}>
      {noInstance !== "" && <InlineAlert severity="info" testId={`${testId}-no-instance`}>{t("issue.noInstance")}</InlineAlert>}
      {runs.length === 0
        ? render(null, true, `${testId}-run`, true)
        : <RunRows runs={runs} testId={testId} render={(run, own, id) => render(run, own, id, false)} />}
    </Stack>
  );
}

/**
 * **Every run of a role, as the same row** (JSW-25), newest first: its order among them ("2 of 3", counted in the order
 * they started; the newest also "latest"), what it was where it says (a revision of an earlier run, a landing's own
 * review), its state and when. The latest and a live one are open; the latest's panel is the one that acts (its test id
 * `<testId>-run`); the others' `<testId>-row-<id>-panel`, read only. A row's transcript is read only once it opens.
 * Under its plate, open or closed, its numbers (JSW-58, `RunNumbers`: `<row>-numbers`).
 */
function RunRows({ runs, render, testId }: { runs: SetupRun[]; render: (run: SetupRun, own: boolean, testId: string) => ReactNode; testId: string }) {
  return (
    <Stack sx={{ gap: 1 }} data-testid={`${testId}-rows`}>
      {runs.map((run, i) => (
        <RunRow
          key={run.id}
          run={run}
          order={runs.length - i}
          total={runs.length}
          own={i === 0}
          render={render}
          panelTestId={i === 0 ? `${testId}-run` : `${testId}-row-${run.id}-panel`}
          testId={`${testId}-row-${run.id}`}
        />
      ))}
    </Stack>
  );
}

type RunRowProps = {
  run: SetupRun;
  order: number;
  total: number;
  own: boolean;
  render: (run: SetupRun, own: boolean, testId: string) => ReactNode;
  panelTestId: string;
  testId: string;
};

function RunRow({ run, order, total, own, render, panelTestId, testId }: RunRowProps) {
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
          <Chip size="small" variant="outlined" label={t(order === total ? "issue.runOrderLatest" : "issue.runOrder", { n: order, total })} data-testid={`${testId}-order`} />
          {run.landing_review !== null && <Chip size="small" color="info" variant="outlined" label={t("issue.runLandingReview")} data-testid={`${testId}-landing-review`} />}
          {run.revises !== null && <Chip size="small" variant="outlined" label={t("issue.runRevises", { id: run.revises })} data-testid={`${testId}-revises`} />}
        </>
      }
      preview={<span dir="ltr">{new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(at))}</span>}
      figures={<RunNumbers run={fromSetupRun(run)} testId={`${testId}-numbers`} />}
      tone={own ? "info" : "neutral"}
      expanded={open}
      onChange={setOpen}
      headingLevel={2}
      testId={testId}
    >
      {open ? render(run, own, panelTestId) : null}
    </ExpandableRow>
  );
}

/** An earlier landing, folded (JSW-25): its state and when on the plate; its steps, merges and error inside. */
function EarlierLanding({ landing, when, testId }: { landing: Landing; when: When; testId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <ExpandableRow
      title={t("issue.landingRow", { id: landing.id })}
      meta={<StateBadge state={LANDING_BADGE[landing.status]} label={t(`instances.landing.state.${landing.status}`)} size="small" testId={`${testId}-status`} />}
      preview={<span dir="ltr">{when(landing.finished ?? landing.created)}</span>}
      expanded={open}
      onChange={setOpen}
      headingLevel={4}
      testId={testId}
    >
      {open ? <LandingLine landing={landing} when={when} testId={`${testId}-line`} /> : null}
    </ExpandableRow>
  );
}

/** With more than one instance (the issue was re-planned), which one the Stack and Landing tabs show: the live one
 * first, then the wiped and gone ones, newest first. */
function InstancePicker({ work, onPick }: { work: IssueWork; onPick: (id: number) => void }) {
  const { t } = useTranslation();
  if (work.instances.length < 2) return null;
  return (
    <SelectField
      label={t("issue.instance")}
      value={String(work.shown ?? "")}
      onChange={(value) => onPick(Number(value))}
      options={work.instances.map((i) => ({
        value: String(i.id),
        label: t("issue.instanceOption", { n: i.n ?? "?", state: t(`instances.state.${i.state}`), path: i.worktree_path }),
      }))}
      testId="issue-instance-pick"
    />
  );
}
