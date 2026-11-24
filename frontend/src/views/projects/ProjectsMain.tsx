import { useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import type { Project } from "../../api/types";
import { listProjects } from "../../api/workspace";
import { ProjectKeyChip } from "../../blocks/status";
import { InlineAlert } from "../../design-system/components/feedback";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { fullNumber } from "../../lib/workspace/format";
import { projectSlots } from "../../lib/workspace/projectSlots";
import { useIsStaff } from "../auth/AuthProvider";
import ScreenHeader from "../shared/ScreenHeader";
import RegisterProjectDialog from "./RegisterProjectDialog";
import { useLoad } from "../shared/useLoad";

type Column = "key" | "name" | "base" | "commits" | "issues" | "conversations" | "worktrees" | "path";

/** `/projects` — every registered project, each opening its own page; staff register one here. */
export default function ProjectsMain() {
  const { t, i18n } = useTranslation();
  const [sort, setSort] = useState<DataTableSort<Column>>({ column: "name", direction: "asc" });
  const [registering, setRegistering] = useState(false);
  const staff = useIsStaff();
  const navigate = useNavigate();
  const loaded = useLoad(listProjects, "projects");
  const projects = loaded.data ?? [];
  const slot = projectSlots(projects.map((p) => p.slug));
  const n = (v: number | null) => (v === null ? t("common.notMeasured") : fullNumber(v, i18n.language));
  const columns: DataTableColumn<Project, Column>[] = [
    { id: "key", header: t("projects.columns.key"), sortable: true, sortValue: (p) => p.jira_key, render: (p) => <ProjectKeyChip projectKey={p.jira_key || "—"} name={p.name} slot={slot(p.slug)} testId={`projects-key-${p.slug}`} /> },
    { id: "name", header: t("projects.columns.name"), sortable: true, sortValue: (p) => p.name.toLowerCase(), dir: "auto", render: (p) => p.name },
    { id: "base", header: t("projects.columns.base"), sortable: true, sortValue: (p) => p.default_base_branch, dir: "ltr", render: (p) => p.default_base_branch },
    { id: "commits", header: t("projects.columns.commits"), align: "end", sortable: true, firstDirection: "desc", sortValue: (p) => p.counts.commits, render: (p) => n(p.counts.commits) },
    { id: "issues", header: t("projects.columns.issues"), align: "end", sortable: true, firstDirection: "desc", sortValue: (p) => p.counts.issues, render: (p) => n(p.counts.issues) },
    { id: "conversations", header: t("projects.columns.conversations"), align: "end", sortable: true, firstDirection: "desc", sortValue: (p) => p.counts.conversations, render: (p) => n(p.counts.conversations) },
    { id: "worktrees", header: t("projects.columns.worktrees"), align: "end", sortable: true, firstDirection: "desc", sortValue: (p) => p.counts.worktrees, render: (p) => n(p.counts.worktrees) },
    { id: "path", header: t("projects.columns.path"), dir: "ltr", render: (p) => <Box component="span" sx={{ fontFamily: "monospace", color: "text.secondary" }}>{p.repo_path}</Box> },
  ];
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, height: "100%", minHeight: 0 }}>
      <ScreenHeader
        title={t("pages.projects")}
        subtitle={t("projects.intro")}
        actions={
          staff ? (
            <Button variant="contained" startIcon={<AddRoundedIcon />} onClick={() => setRegistering(true)} data-testid="projects-register">
              {t("register.open")}
            </Button>
          ) : (
            <Button component={RouterLink} to="/login?next=%2Fprojects" data-testid="projects-sign-in">
              {t("register.signIn")}
            </Button>
          )
        }
      />
      <RegisterProjectDialog
        open={registering}
        onClose={() => setRegistering(false)}
        // Its checklist first: registration queued the first statuscheck.
        onRegistered={(project) => navigate(`/projects/${project.slug}/setup`)}
      />
      {loaded.error !== undefined && <InlineAlert severity="error" testId="projects-error">{t("projects.error")}</InlineAlert>}
      <DataTable<Project, Column>
        columns={columns}
        rows={projects}
        rowId={(p) => p.slug}
        sort={sort}
        onSort={(column, direction) => setSort({ column, direction })}
        hint={t("common.sortHint")}
        rowLink={(p) => ({ component: RouterLink, to: `/projects/${p.slug}` })}
        linkColumn="name"
        loading={loaded.loading}
        loadingLabel={t("projects.loading")}
        emptyLabel={t("projects.empty")}
        ariaLabel={t("pages.projects")}
        testId="projects-table"
      />
    </Box>
  );
}
