import { useMemo, useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { listIssues, listProjects } from "../../api/workspace";
import { IssuesTable, type IssueRow } from "../../blocks/tables";
import { InlineAlert } from "../../design-system/components/feedback";
import { SearchField, SelectField, SwitchField } from "../../design-system/components/forms";
import { issuePath } from "../../lib/workspace/issuePath";
import { isDone } from "../../lib/workspace/jiraStatus";
import { issueRows } from "../shared/issueRows";
import { treeOf } from "./issueTree";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";

/** Each key opens its own page (JSW-96): an epic's, a story's, or the issue's view (JSW-23); its Jira page the icon beside it. */
const issueView = (row: IssueRow) => ({ component: RouterLink, to: issuePath(row.key, row.kind) });

/** `/issues` — every project's Jira issues as a tree (epics, stories, issues), filtered by project, words and done-ness. */
export default function IssuesMain() {
  const { t } = useTranslation();
  const [project, setProject] = useState("");
  const [search, setSearch] = useState("");
  const [hideDone, setHideDone] = useState(false);
  const loaded = useLoad(() => Promise.all([listIssues(), listProjects()]), "issues");
  const [issues, projects] = loaded.data ?? [undefined, []];

  const words = search.trim().toLowerCase();
  const tree = useMemo(() => {
    if (issues === undefined) return undefined;
    const found = treeOf(
      issues.results,
      (i) =>
        (project === "" || i.project === project) &&
        (!hideDone || !isDone(i.status)) &&
        (words === "" || i.key.toLowerCase().includes(words) || i.summary.toLowerCase().includes(words)),
      words !== "",
    );
    return { ...found, rows: issueRows(found.issues, projects) };
  }, [issues, projects, project, words, hideDone]);
  const filtered = project !== "" || words !== "" || hideDone;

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
        {issues !== undefined && tree !== undefined && (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="issues-count">
            {t(tree.parents > 0 ? "issues.countParents" : "issues.count", { shown: tree.matched, total: issues.count, parents: tree.parents })}
          </Typography>
        )}
      </Box>
      <IssuesTable
        rows={tree?.rows ?? []}
        loading={loaded.loading}
        filtered={filtered}
        issueLink={issueView}
        tree={{ open: tree?.open }}
        ariaLabel={t("pages.issues")}
        testId="issues-table"
      />
    </Box>
  );
}
