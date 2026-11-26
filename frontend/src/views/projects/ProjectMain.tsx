import { useState } from "react";
import { Link as RouterLink, Navigate, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import type { Commit, Conversation, Project, Worktree } from "../../api/types";
import { getProject, listCommits, listConversations, listIssues, listProjects, listWorktrees } from "../../api/workspace";
import { ProjectKeyChip } from "../../blocks/status";
import { IssuesTable } from "../../blocks/tables";
import { StatTile } from "../../design-system/components/cards";
import { InlineAlert } from "../../design-system/components/feedback";
import { KeyValueList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { PanelTabs } from "../../design-system/components/tabs";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { compactNumber, duration, fullNumber, shortDate } from "../../lib/workspace/format";
import { projectSlots } from "../../lib/workspace/projectSlots";
import { ApiError } from "../../api/client";
import { usePageTitle } from "../main/pageTitle";
import { issueRows } from "../shared/issueRows";
import ScreenHeader from "../shared/ScreenHeader";
import InstancesTab from "./InstancesTab";
import SetupTab from "./SetupTab";
import { useLoad } from "../shared/useLoad";

const TABS = ["info", "commits", "issues", "conversations", "worktrees", "instances", "setup"] as const;
type Tab = (typeof TABS)[number];

/** `/projects/:slug/:tab?` — one project: its figures, history, issues, conversations, worktrees, instances and setup. */
export default function ProjectMain() {
  const { t } = useTranslation();
  const { slug = "", tab } = useParams();
  const loaded = useLoad(() => Promise.all([getProject(slug), listProjects()]), `project:${slug}`);
  const project = loaded.data?.[0];
  usePageTitle(project?.name);

  if (tab !== undefined && !(TABS as readonly string[]).includes(tab)) return <Navigate to={`/projects/${slug}`} replace />;
  if (loaded.loading) return <LoadingLine testId="project-loading">{t("project.loading")}</LoadingLine>;
  if (project === undefined) {
    const missing = loaded.error instanceof ApiError && loaded.error.status === 404;
    return <InlineAlert severity={missing ? "warning" : "error"} testId="project-error">{missing ? t("project.notFound", { slug }) : t("project.error")}</InlineAlert>;
  }
  const slot = projectSlots(loaded.data![1].map((p) => p.slug))(project.slug);
  const current: Tab = (tab as Tab | undefined) ?? "info";

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, height: "100%", minHeight: 0 }}>
      <ScreenHeader
        title={project.name}
        subtitle={<Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{project.repo_path}</Box>}
        actions={<ProjectKeyChip projectKey={project.jira_key || "—"} name={project.name} slot={slot} testId="project-key" />}
      />
      <PanelTabs
        tabs={TABS.map((id) => ({ id, label: t(`project.tabs.${id}`), link: { component: RouterLink, to: id === "info" ? `/projects/${slug}` : `/projects/${slug}/${id}` } }))}
        value={current}
        fullWidth={false}
        ariaLabel={t("project.tabsLabel")}
        testId="project-tabs"
      />
      {current === "info" && <InfoTab project={project} />}
      {current === "commits" && <CommitsTab slug={slug} />}
      {current === "issues" && <IssuesTab project={project} />}
      {current === "conversations" && <ConversationsTab project={project} />}
      {current === "worktrees" && <WorktreesTab slug={slug} />}
      {current === "instances" && <InstancesTab slug={slug} />}
      {current === "setup" && <SetupTab slug={slug} />}
    </Box>
  );
}

function InfoTab({ project }: { project: Project }) {
  const { t, i18n } = useTranslation();
  const n = (v: number | null) => (v === null ? t("common.notMeasured") : fullNumber(v, i18n.language));
  // A sync's moment: the date and time, in the reader's own zone (it is the app's clock, not a record's).
  const when = (v: string | null) =>
    v === null ? t("project.never") : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const stats = [
    { id: "commits", value: project.counts.commits },
    { id: "issues", value: project.counts.issues },
    { id: "conversations", value: project.counts.conversations },
    { id: "branches", value: project.counts.branches },
    { id: "worktrees", value: project.counts.worktrees },
  ] as const;
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fill, minmax(160px, 1fr))" }}>
        {stats.map((s) => <StatTile key={s.id} label={t(`project.stats.${s.id}`)} value={n(s.value)} testId={`project-stat-${s.id}`} />)}
      </Box>
      <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" } }}>
        <Box>
          <Typography variant="h6" component="h2" sx={{ mb: 1 }}>{t("project.git")}</Typography>
          <KeyValueList
            testId="project-git"
            rows={[
              { id: "path", label: t("project.fields.path"), value: project.repo_path, dir: "ltr" },
              { id: "remote", label: t("project.fields.remote"), value: project.remote || "—", dir: "ltr" },
              { id: "base", label: t("project.fields.base"), value: project.default_base_branch || "—", dir: "ltr" },
              { id: "production", label: t("project.fields.production"), value: project.production_branch || "—", dir: "ltr" },
              { id: "current", label: t("project.fields.current"), value: project.current_branch || "—", dir: "ltr" },
              { id: "tip", label: t("project.fields.tip"), value: project.tip_sha.slice(0, 10) || "—", dir: "ltr" },
              { id: "synced", label: t("project.fields.synced"), value: when(project.synced_at), dir: "ltr" },
            ]}
          />
        </Box>
        <Box>
          <Typography variant="h6" component="h2" sx={{ mb: 1 }}>{t("project.jira")}</Typography>
          <KeyValueList
            testId="project-jira"
            rows={[
              { id: "key", label: t("project.fields.jiraKey"), value: project.jira_key || "—", dir: "ltr" },
              { id: "site", label: t("project.fields.jiraSite"), value: project.jira_url || "—", dir: "ltr" },
              { id: "statuses", label: t("project.fields.statuses"), value: project.statuses.join(" → ") || "—", dir: "auto" },
              { id: "imported", label: t("project.fields.imported"), value: when(project.imported_at), dir: "ltr" },
              { id: "jiraSynced", label: t("project.fields.jiraSynced"), value: when(project.jira_synced_at), dir: "ltr" },
              { id: "conversationsSynced", label: t("project.fields.conversationsSynced"), value: when(project.conversations_synced_at), dir: "ltr" },
            ]}
          />
        </Box>
      </Box>
    </Box>
  );
}

function usePaging(labelKey: string) {
  const { t } = useTranslation();
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(50);
  return {
    page,
    rowsPerPage,
    onPageChange: setPage,
    onRowsPerPageChange: (rows: number) => {
      setRowsPerPage(rows);
      setPage(0);
    },
    labelRowsPerPage: t(labelKey),
    labelDisplayedRows: ({ from, to, count }: { from: number; to: number; count: number }) => t("issues.displayed", { from, to, count }),
  };
}

type CommitColumn = "sha" | "date" | "author" | "subject" | "refs";

function CommitsTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const loaded = useLoad(() => listCommits(slug), `commits:${slug}`);
  const [sort, setSort] = useState<DataTableSort<CommitColumn>>({ column: "date", direction: "desc" });
  const paging = usePaging("issues.rowsPerPage");
  const columns: DataTableColumn<Commit, CommitColumn>[] = [
    { id: "sha", header: t("project.commits.columns.sha"), dir: "ltr", render: (c) => <Box component="span" sx={{ fontFamily: "monospace" }}>{c.sha.slice(0, 8)}</Box> },
    { id: "date", header: t("project.commits.columns.date"), sortable: true, firstDirection: "desc", sortValue: (c) => c.date, dir: "ltr", render: (c) => shortDate(c.date, i18n.language) },
    { id: "author", header: t("project.commits.columns.author"), sortable: true, sortValue: (c) => c.author, dir: "auto", render: (c) => c.author },
    { id: "subject", header: t("project.commits.columns.subject"), dir: "auto", render: (c) => <Box sx={{ maxWidth: 640, overflow: "hidden", textOverflow: "ellipsis" }} title={c.subject}>{c.subject}</Box> },
    { id: "refs", header: t("project.commits.columns.refs"), dir: "ltr", render: (c) => <Box component="span" sx={{ color: "text.secondary" }}>{c.refs.join(", ")}</Box> },
  ];
  if (loaded.error !== undefined) return <InlineAlert severity="error" testId="project-commits-error">{t("project.error")}</InlineAlert>;
  return (
    <DataTable<Commit, CommitColumn>
      columns={columns}
      rows={loaded.data?.results ?? []}
      rowId={(c) => c.sha}
      sort={sort}
      onSort={(column, direction) => setSort({ column, direction })}
      hint={t("common.sortHint")}
      paging={paging}
      loading={loaded.loading}
      loadingLabel={t("project.loading")}
      emptyLabel={t("project.commits.empty")}
      density="dense"
      ariaLabel={t("project.tabs.commits")}
      testId="project-commits"
    />
  );
}

function IssuesTab({ project }: { project: Project }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => listIssues({ project: project.slug }), `issues:${project.slug}`);
  if (loaded.error !== undefined) return <InlineAlert severity="error" testId="project-issues-error">{t("issues.error")}</InlineAlert>;
  return <IssuesTable rows={issueRows(loaded.data?.results ?? [], [project])} showProject={false} loading={loaded.loading} ariaLabel={t("project.tabs.issues")} testId="project-issues" />;
}

type ConversationColumn = "started" | "skill" | "issue" | "provider" | "turns" | "tokens" | "tools" | "duration" | "where";

function ConversationsTab({ project }: { project: Project }) {
  const { t, i18n } = useTranslation();
  const loaded = useLoad(() => listConversations({ project: project.slug }), `conversations:${project.slug}`);
  const [sort, setSort] = useState<DataTableSort<ConversationColumn>>({ column: "started", direction: "desc" });
  const paging = usePaging("issues.rowsPerPage");
  const dash = t("common.notMeasured");
  const n = (v: number | null) => (v === null ? dash : fullNumber(v, i18n.language));
  if (!project.collects_conversations) return <InlineAlert severity="info" testId="project-conversations-off">{t("project.conversations.notCollected")}</InlineAlert>;
  if (loaded.error !== undefined) return <InlineAlert severity="error" testId="project-conversations-error">{t("project.error")}</InlineAlert>;
  const columns: DataTableColumn<Conversation, ConversationColumn>[] = [
    { id: "started", header: t("project.conversations.columns.started"), sortable: true, firstDirection: "desc", sortValue: (c) => c.first_ts, dir: "ltr", render: (c) => (c.first_ts ? shortDate(c.first_ts, i18n.language) : dash) },
    { id: "skill", header: t("project.conversations.columns.skill"), sortable: true, sortValue: (c) => c.skill, dir: "ltr", render: (c) => c.skill || dash },
    { id: "issue", header: t("project.conversations.columns.issue"), sortable: true, sortValue: (c) => c.issue_key, dir: "ltr", render: (c) => <Box sx={{ maxWidth: 160, overflow: "hidden", textOverflow: "ellipsis" }} title={c.issue_key}>{c.issue_key || dash}</Box> },
    { id: "provider", header: t("project.conversations.columns.provider"), sortable: true, sortValue: (c) => c.provider, dir: "ltr", render: (c) => c.provider },
    { id: "turns", header: t("project.conversations.columns.turns"), align: "end", sortable: true, firstDirection: "desc", sortValue: (c) => c.skill_turns, render: (c) => n(c.skill_turns) },
    { id: "tokens", header: t("project.conversations.columns.tokens"), align: "end", sortable: true, firstDirection: "desc", sortValue: (c) => c.token_total, render: (c) => (c.token_total === null ? dash : compactNumber(c.token_total, i18n.language)) },
    { id: "tools", header: t("project.conversations.columns.tools"), align: "end", sortable: true, firstDirection: "desc", sortValue: (c) => c.tool_calls, render: (c) => n(c.tool_calls) },
    { id: "duration", header: t("project.conversations.columns.duration"), align: "end", sortable: true, firstDirection: "desc", sortValue: (c) => c.wall_clock_s, dir: "ltr", render: (c) => (c.wall_clock_s === null ? dash : duration(c.wall_clock_s)) },
    { id: "where", header: t("project.conversations.columns.where"), sortable: true, sortValue: (c) => c.provenance, dir: "ltr", render: (c) => c.provenance || dash },
  ];
  return (
    <DataTable<Conversation, ConversationColumn>
      columns={columns}
      rows={loaded.data?.results ?? []}
      rowId={(c) => `${c.provider}:${c.session_id}:${c.skill}`}
      rowLink={(c) => ({ component: RouterLink, to: `/projects/${project.slug}/conversations/${c.id}` })}
      sort={sort}
      onSort={(column, direction) => setSort({ column, direction })}
      hint={t("common.sortHint")}
      paging={paging}
      loading={loaded.loading}
      loadingLabel={t("project.loading")}
      emptyLabel={t("project.conversations.empty")}
      density="dense"
      ariaLabel={t("project.tabs.conversations")}
      testId="project-conversations"
    />
  );
}

type WorktreeColumn = "path" | "branch" | "head" | "flags";

function WorktreesTab({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => listWorktrees(slug), `worktrees:${slug}`);
  if (loaded.error !== undefined) return <InlineAlert severity="error" testId="project-worktrees-error">{t("project.error")}</InlineAlert>;
  const columns: DataTableColumn<Worktree, WorktreeColumn>[] = [
    { id: "path", header: t("project.worktrees.columns.path"), dir: "ltr", render: (w) => <Box component="span" sx={{ fontFamily: "monospace" }}>{w.path}</Box> },
    { id: "branch", header: t("project.worktrees.columns.branch"), dir: "ltr", render: (w) => w.branch || "—" },
    { id: "head", header: t("project.worktrees.columns.head"), dir: "ltr", render: (w) => <Box component="span" sx={{ fontFamily: "monospace" }}>{w.head.slice(0, 8)}</Box> },
    { id: "flags", header: t("project.worktrees.columns.flags"), render: (w) => [w.locked && t("project.worktrees.locked"), w.prunable && t("project.worktrees.prunable")].filter(Boolean).join(", ") },
  ];
  return (
    <DataTable<Worktree, WorktreeColumn>
      columns={columns}
      rows={loaded.data ?? []}
      rowId={(w) => w.path}
      loading={loaded.loading}
      loadingLabel={t("project.loading")}
      emptyLabel={t("project.worktrees.empty")}
      density="dense"
      ariaLabel={t("project.tabs.worktrees")}
      testId="project-worktrees"
    />
  );
}
