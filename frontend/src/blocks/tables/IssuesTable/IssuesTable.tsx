import { useState } from "react";
import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import OpenInNewRoundedIcon from "@mui/icons-material/OpenInNewRounded";
import { useTranslation } from "react-i18next";

import { linkProps, type LinkTarget } from "../../../design-system/components/link";
import { IconAction } from "../../../design-system/components/toolbars";

import { sortRows } from "../../../design-system/components/tables";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../../design-system/patterns/tables";
import { shortDate } from "../../../lib/workspace/format";
import type { IssueKind } from "../../../lib/workspace/issuePath";
import { IssueStatusChip, IssueTypeIcon, ProjectKeyChip } from "../../status";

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
  /** What it is to the app (JSW-96): the screen's `issueLink` picks its page by it. */
  kind?: IssueKind;
  /** Its Jira parent's key (its epic, or its story): in a `tree`, the row it sits under when that row is shown. */
  parentKey?: string;
};

/** A row as a tree shows it: how deep it sits, and whether it holds rows. */
type Shown = IssueRow & { depth?: number; branch?: boolean };

/** A tree's rows (JSW-96): each under its parent's row when that row is among them, a top-level row otherwise. */
export type IssuesTree = {
  /** The rows open until the reader toggles them (a search's matches' parents); a new set forgets the toggles. */
  open?: ReadonlySet<string>;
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
  /**
   * Rows that are a tree, as Jira's List view (JSW-96): an Epic's or a story's children under it, its row opening
   * and closing them; each level sorted by the sort. Absent, a flat table.
   */
  tree?: IssuesTree;
  /** The table's accessible name. */
  ariaLabel: string;
  testId: string;
};

const NOTHING_TOGGLED: ReadonlyMap<string, boolean> = new Map();

/** The rows in tree order: each level sorted by `order`, a branch's children after it while it is open. */
function walk(rows: readonly IssueRow[], order: (level: readonly IssueRow[]) => readonly IssueRow[], isOpen: (key: string) => boolean): Shown[] {
  const keys = new Set(rows.map((r) => r.key));
  const children = new Map<string, IssueRow[]>();
  const roots: IssueRow[] = [];
  for (const row of rows) {
    const parent = row.parentKey !== undefined && row.parentKey !== "" && row.parentKey !== row.key && keys.has(row.parentKey) ? row.parentKey : undefined;
    if (parent === undefined) roots.push(row);
    else children.set(parent, [...(children.get(parent) ?? []), row]);
  }
  const shown: Shown[] = [];
  const seen = new Set<string>();
  const visit = (level: readonly IssueRow[], depth: number) => {
    for (const row of order(level)) {
      if (seen.has(row.key)) continue; // a parent loop in the data: each row once
      seen.add(row.key);
      const held = children.get(row.key);
      shown.push({ ...row, depth, branch: held !== undefined });
      if (held !== undefined && isOpen(row.key)) visit(held, depth + 1);
    }
  };
  visit(roots, 0);
  return shown;
}

/**
 * **Jira issues as a table** — key with its type's icon (linking to the issue's page in the app, with its Jira page an
 * icon beside it; or, with no `issueLink`, to the issue on its own project's Jira site), project
 * as its coloured key chip, summary, type, status as the board names it, created and updated;
 * sortable, newest first by default, paged; as a `tree`, an Epic's and a story's rows open and close their children.
 * Presentational: the rows are the caller's.
 */
function IssuesTable({ rows, showProject = true, paged = true, loading = false, filtered = false, issueLink, tree, ariaLabel, testId }: IssuesTableProps) {
  const { t, i18n } = useTranslation();
  const [sort, setSort] = useState<DataTableSort<Column>>({ column: "created", direction: "desc" });
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);
  // The reader's own toggles, kept while the tree's default stays the same set.
  const [toggled, setToggled] = useState<{ base: ReadonlySet<string> | undefined; map: ReadonlyMap<string, boolean> }>({ base: tree?.open, map: NOTHING_TOGGLED });
  const toggles = toggled.base === tree?.open ? toggled.map : NOTHING_TOGGLED;
  const isOpen = (key: string) => toggles.get(key) ?? tree?.open?.has(key) ?? false;
  const columns: DataTableColumn<Shown, Column>[] = [
    {
      id: "key",
      header: t("issues.columns.key"),
      sortable: true,
      sortValue: (r) => r.key,
      dir: "ltr",
      render: (r) =>
        issueLink !== undefined ? (
          <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, whiteSpace: "nowrap" }}>
            <IssueTypeIcon type={r.type} testId={`${testId}-type-${r.key}`} />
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
        ) : (
          <Box component="span" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, whiteSpace: "nowrap" }}>
            <IssueTypeIcon type={r.type} testId={`${testId}-type-${r.key}`} />
            {r.browseUrl === undefined ? (
              r.key
            ) : (
              <Link href={r.browseUrl} target="_blank" rel="noreferrer" underline="hover" data-testid={`${testId}-key-${r.key}`}>
                {r.key}
              </Link>
            )}
          </Box>
        ),
    },
    ...(showProject
      ? [{
          id: "project" as const,
          header: t("issues.columns.project"),
          sortable: true,
          sortValue: (r: Shown) => r.project.key,
          render: (r: Shown) => <ProjectKeyChip projectKey={r.project.key} name={r.project.name} slot={r.project.slot} testId={`${testId}-project-${r.key}`} />,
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
  const sortValue = columns.find((c) => c.id === sort.column)?.sortValue;
  // Walked on each render: a list of a few thousand rows, linear.
  const walked =
    tree === undefined
      ? undefined
      : walk(rows, (level) => (sortValue === undefined ? level : sortRows(level, sort.column, sort.direction, (r) => sortValue(r))), isOpen);
  const toggle = (row: Shown) => setToggled({ base: tree?.open, map: new Map(toggles).set(row.key, !isOpen(row.key)) });
  return (
    <DataTable<Shown, Column>
      columns={columns}
      rows={walked ?? rows}
      rowId={(r) => r.key}
      sorted={walked !== undefined}
      tree={
        walked === undefined
          ? undefined
          : {
              depth: (r) => r.depth ?? 0,
              open: (r) => (r.branch === true ? isOpen(r.key) : undefined),
              onToggle: toggle,
              toggleLabel: (r, open) => t(open ? "issues.closeRow" : "issues.openRow", { key: r.key }),
              toggleTestId: (r) => `${testId}-toggle-${r.key}`,
            }
      }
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
