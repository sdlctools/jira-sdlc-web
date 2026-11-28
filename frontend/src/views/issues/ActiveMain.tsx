import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { ActiveIssue, ActiveIssues } from "../../api/types";
import { getActiveIssues } from "../../api/workspace";
import { IssueStatusChip, ProjectKeyChip } from "../../blocks/status";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { ExpandableRow } from "../../design-system/components/lists";
import { EmptyState, LoadingLine } from "../../design-system/components/states";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { INSTANCES_POLL_MS } from "../projects/InstancesTab";
import { INSTANCE_FAMILIES } from "../projects/instanceState";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { STATE_BADGE } from "../projects/instanceState";
import { MergeConflictBadges } from "../shared/MergeConflicts";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";

const GROUPS = ["waiting", "running", "rest", "quiet"] as const;
type GroupId = (typeof GROUPS)[number];
type Column = "key" | "summary" | "project" | "status" | "stack" | "live" | "merge" | "run";

/** How often the page asks again while something is going (as the Instances tab), only while the event stream is down. */
export const ACTIVE_POLL_MS = INSTANCES_POLL_MS;

/**
 * `/active` — **the issues in flight, across every project** (JSW-23): those with an instance whose Jira status isn't
 * their project's Done, and any with a run, an op or a landing going. Grouped: what waits on you first (a run's
 * question, a reviewer-approved issue not merged yet), then what runs, then the rest. The quiet ones (no stack and no
 * run: old worktrees whose issues never reached Done) fold into one row at the end, closed (JSW-25), so the work in
 * flight is what shows. Each row opens the issue's view.
 */
export default function ActiveMain() {
  const { t } = useTranslation();
  const loaded = useLoad(getActiveIssues, "active");
  const [latest, setLatest] = useState<ActiveIssues | null>(null);
  const data = latest ?? loaded.data ?? null;
  const live = data?.live ?? false;

  // Any project's work in flight moving says when to read again (JSW-42); a poll only while the stream is down.
  useEventRefresh(ofFamilies(INSTANCE_FAMILIES), () => void getActiveIssues().then(setLatest, () => undefined),
    { active: live, fallbackMs: ACTIVE_POLL_MS });

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <ScreenHeader title={t("pages.active")} subtitle={t("active.intro")} />
      {data === null && loaded.error !== undefined && <InlineAlert severity="error" testId="active-error">{t("active.error")}</InlineAlert>}
      {data === null && loaded.error === undefined && <LoadingLine testId="active-loading">{t("active.loading")}</LoadingLine>}
      {data !== null && data.rows.length === 0 && <EmptyState testId="active-empty">{t("active.empty")}</EmptyState>}
      {data !== null &&
        GROUPS.map((group) => {
          const rows = data.rows.filter((r) => r.group === group);
          if (rows.length === 0) return null;
          return group === "quiet" ? <QuietGroup key={group} rows={rows} /> : <Group key={group} group={group} rows={rows} />;
        })}
    </Box>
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

function Group({ group, rows, heading = true }: { group: GroupId; rows: ActiveIssue[]; heading?: boolean }) {
  const { t, i18n } = useTranslation();
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const testId = heading ? `active-${group}` : `active-${group}-rows`;
  const columns: DataTableColumn<ActiveIssue, Column>[] = [
    { id: "key", header: t("active.columns.key"), dir: "ltr", render: (r) => r.key },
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
            label={r.live === "waiting" ? t(`issue.waitingOn.${r.waiting_on || "ask"}`) : t("issue.live.running")}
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
          t("active.run", { role: t(`issue.roles.${r.latest_run.kind}`), status: t(`setup.runs.status.${r.latest_run.status}`), when: when(r.latest_run.created) })
        ),
    },
  ];
  return (
    <Stack component="section" {...(heading ? { "aria-labelledby": `${testId}-title` } : { "aria-label": t(`active.groups.${group}`) })} sx={{ gap: 1 }} data-testid={testId}>
      {heading && <Typography variant="h6" component="h2" id={`${testId}-title`}>{t(`active.groups.${group}`)}</Typography>}
      <DataTable<ActiveIssue, Column>
        columns={columns}
        rows={rows}
        rowId={(r) => `${r.project.slug}:${r.key}`}
        rowLink={(r) => ({ component: RouterLink, to: `/issues/${r.key}` })}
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
