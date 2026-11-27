import { useState } from "react";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import { useTranslation } from "react-i18next";

import { linkProps, type LinkTarget } from "../../../design-system/components/link";
import { IconAction } from "../../../design-system/components/toolbars";

import { DataTable, type DataTableColumn, type DataTableSort } from "../../../design-system/patterns/tables";
import { shortDate } from "../../../lib/workspace/format";
import { IssueStatusChip, ProjectKeyChip } from "../../status";

/** One issue as the table shows it: the API's issue plus its project's identity. */
export type IssueRow = {
  key: string;
  summary: string;
  type: string;
  status: string;
  created: string;
  updated: string;
  /** The project's slug, key and name, and its series slot. */
  project: { slug: string; key: string; name: string; slot?: number };
  /** The issue's page on its own project's Jira site, or none when the site is unknown. */
  browseUrl?: string;
};

type Column = "key" | "project" | "summary" | "type" | "status" | "created" | "updated";

export type IssuesTableProps = {
  rows: readonly IssueRow[];
  /** Show the project column (a table spanning projects). Default true. */
  showProject?: boolean;
  /** Page the rows (25 a page) or show them all (a preview). Default true. */
  paged?: boolean;
  loading?: boolean;
  /** The rows were narrowed by a filter: an empty table says "no match", not "none". */
  filtered?: boolean;
  /**
   * Where a key goes in the app (an issue's own view): the key links there, and its Jira page becomes an icon
   * link beside it. Absent, the key links to Jira.
   */
  issueLink?: (row: IssueRow) => LinkTarget;
  /** The table's accessible name. */
  ariaLabel: string;
  testId: string;
};

/**
 * **Jira issues as a table** — key (linking to the issue's view in the app, with its Jira page an icon beside it;
 * or, with no `issueLink`, to the issue on its own project's Jira site), project
 * as its coloured key chip, summary, type, status as the board names it, created and updated;
 * sortable, newest first by default, paged. Presentational: the rows are the caller's.
 */
function IssuesTable({ rows, showProject = true, paged = true, loading = false, filtered = false, issueLink, ariaLabel, testId }: IssuesTableProps) {
  const { t, i18n } = useTranslation();
  const [sort, setSort] = useState<DataTableSort<Column>>({ column: "created", direction: "desc" });
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);
  const columns: DataTableColumn<IssueRow, Column>[] = [
    {
      id: "key",
      header: t("issues.columns.key"),
      sortable: true,
      sortValue: (r) => r.key,
      dir: "ltr",
      render: (r) =>
        issueLink !== undefined ? (
          <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, whiteSpace: "nowrap" }}>
            <Link {...linkProps(issueLink(r))} underline="hover" data-testid={`${testId}-key-${r.key}`}>
              {r.key}
            </Link>
            {r.browseUrl !== undefined && (
              <IconAction
                label={t("issues.openInJira", { key: r.key })}
                link={{ href: r.browseUrl, target: "_blank", rel: "noreferrer" }}
                testId={`${testId}-jira-${r.key}`}
              >
                <OpenInNewRoundedIcon fontSize="small" />
              </IconAction>
            )}
          </Box>
        ) : r.browseUrl === undefined ? (
          r.key
        ) : (
          <Link href={r.browseUrl} target="_blank" rel="noreferrer" underline="hover" data-testid={`${testId}-key-${r.key}`}>
            {r.key}
          </Link>
        ),
    },
    ...(showProject
      ? [{
          id: "project" as const,
          header: t("issues.columns.project"),
          sortable: true,
          sortValue: (r: IssueRow) => r.project.key,
          render: (r: IssueRow) => <ProjectKeyChip projectKey={r.project.key} name={r.project.name} slot={r.project.slot} testId={`${testId}-project-${r.key}`} />,
        }]
      : []),
    {
      id: "summary",
      header: t("issues.columns.summary"),
      sortable: true,
      sortValue: (r) => r.summary.toLowerCase(),
      dir: "auto",
      render: (r) => <Box sx={{ maxWidth: 520, overflow: "hidden", textOverflow: "ellipsis" }} title={r.summary}>{r.summary}</Box>,
    },
    { id: "type", header: t("issues.columns.type"), sortable: true, sortValue: (r) => r.type, render: (r) => r.type },
    { id: "status", header: t("issues.columns.status"), sortable: true, sortValue: (r) => r.status, render: (r) => <IssueStatusChip status={r.status} testId={`${testId}-status-${r.key}`} /> },
    { id: "created", header: t("issues.columns.created"), sortable: true, firstDirection: "desc", sortValue: (r) => r.created, dir: "ltr", render: (r) => shortDate(r.created, i18n.language) },
    { id: "updated", header: t("issues.columns.updated"), sortable: true, firstDirection: "desc", sortValue: (r) => r.updated, dir: "ltr", render: (r) => shortDate(r.updated, i18n.language) },
  ];
  return (
    <DataTable<IssueRow, Column>
      columns={columns}
      rows={rows}
      rowId={(r) => r.key}
      sort={sort}
      onSort={(column, direction) => setSort({ column, direction })}
      hint={t("common.sortHint")}
      paging={
        paged
          ? {
              page,
              rowsPerPage,
              onPageChange: setPage,
              onRowsPerPageChange: (n) => {
                setRowsPerPage(n);
                setPage(0);
              },
              labelRowsPerPage: t("issues.rowsPerPage"),
              labelDisplayedRows: ({ from, to, count }) => t("issues.displayed", { from, to, count }),
            }
          : undefined
      }
      loading={loading}
      loadingLabel={t("issues.loading")}
      emptyLabel={t("issues.empty")}
      noMatchLabel={t("issues.noMatch")}
      filtered={filtered}
      density="dense"
      ariaLabel={ariaLabel}
      testId={testId}
    />
  );
}

export default IssuesTable;
