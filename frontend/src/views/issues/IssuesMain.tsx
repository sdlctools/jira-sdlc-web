import { useMemo, useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { listIssues, listProjects } from "../../api/workspace";
import { IssuesTable, type IssueRow } from "../../blocks/tables";
import { InlineAlert } from "../../design-system/components/feedback";
import { SearchField, SelectField, SwitchField } from "../../design-system/components/forms";
import { isDone } from "../../lib/workspace/jiraStatus";
import { issueRows } from "../shared/issueRows";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";

/** Each key opens the issue's own view (JSW-23); its Jira page is the icon beside it. */
const issueView = (row: IssueRow) => ({ component: RouterLink, to: `/issues/${row.key}` });

/** `/issues` — every project's Jira issues in one table, filtered by project, words and done-ness. */
export default function IssuesMain() {
  const { t } = useTranslation();
  const [project, setProject] = useState("");
  const [search, setSearch] = useState("");
  const [hideDone, setHideDone] = useState(false);
  const loaded = useLoad(() => Promise.all([listIssues(), listProjects()]), "issues");
  const [issues, projects] = loaded.data ?? [undefined, []];

  const rows = useMemo(() => {
    if (issues === undefined) return [];
    const words = search.trim().toLowerCase();
    return issueRows(
      issues.results.filter(
        (i) =>
          (project === "" || i.project === project) &&
          (!hideDone || !isDone(i.status)) &&
          (words === "" || i.key.toLowerCase().includes(words) || i.summary.toLowerCase().includes(words)),
      ),
      projects,
    );
  }, [issues, projects, project, search, hideDone]);
  const filtered = project !== "" || search.trim() !== "" || hideDone;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, height: "100%", minHeight: 0 }}>
      <ScreenHeader title={t("pages.issues")} subtitle={t("issues.intro")} />
      {loaded.error !== undefined && <InlineAlert severity="error" testId="issues-error">{t("issues.error")}</InlineAlert>}
      <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 2 }}>
        <SelectField
          label={t("issues.project")}
          value={project}
          onChange={setProject}
          options={[{ value: "", label: t("issues.allProjects") }, ...projects.map((p) => ({ value: p.slug, label: `${p.jira_key} · ${p.name}` }))]}
          testId="issues-project"
        />
        <SearchField label={t("issues.search")} value={search} onChange={setSearch} clearLabel={t("issues.clearSearch")} testId="issues-search" />
        <SwitchField label={t("issues.hideDone")} checked={hideDone} onChange={setHideDone} testId="issues-hide-done" />
        {issues !== undefined && (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="issues-count">
            {t("issues.count", { shown: rows.length, total: issues.count })}
          </Typography>
        )}
      </Box>
      <IssuesTable rows={rows} loading={loaded.loading} filtered={filtered} issueLink={issueView} ariaLabel={t("pages.issues")} testId="issues-table" />
    </Box>
  );
}
