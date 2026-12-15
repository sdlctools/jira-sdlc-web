import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";

import type { Conversation } from "../../api/types";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { compactNumber, duration, fullNumber, shortDate } from "../../lib/workspace/format";

type Column = "started" | "skill" | "issue" | "provider" | "turns" | "tokens" | "tools" | "duration" | "where";

type Props = {
  /** The project the conversations belong to: each row opens its transcript under it. */
  slug: string;
  rows: readonly Conversation[];
  loading?: boolean;
  ariaLabel: string;
  testId: string;
};

/**
 * **Synced conversations as a table**, newest first, each row opening its transcript: its skill, issue, assistant,
 * turns, tokens, tool calls, wall clock and where it ran. Unmeasured is a dash, not zero. A project's Conversations
 * tab, and an issue's (JSW-23).
 */
export default function ConversationsTable({ slug, rows, loading = false, ariaLabel, testId }: Props) {
  const { t, i18n } = useTranslation();
  const [sort, setSort] = useState<DataTableSort<Column>>({ column: "started", direction: "desc" });
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(50);
  const dash = t("common.notMeasured");
  const n = (v: number | null) => (v === null ? dash : fullNumber(v, i18n.language));
  const columns: DataTableColumn<Conversation, Column>[] = [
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
    <DataTable<Conversation, Column>
      columns={columns}
      rows={rows}
      rowId={(c) => `${c.provider}:${c.session_id}:${c.skill}`}
      rowLink={(c) => ({ component: RouterLink, to: `/projects/${slug}/conversations/${c.id}` })}
      sort={sort}
      onSort={(column, direction) => setSort({ column, direction })}
      hint={t("common.sortHint")}
      paging={{
        page,
        rowsPerPage,
        onPageChange: setPage,
        onRowsPerPageChange: (rows: number) => {
          setRowsPerPage(rows);
          setPage(0);
        },
        labelRowsPerPage: t("issues.rowsPerPage"),
        labelDisplayedRows: ({ from, to, count }: { from: number; to: number; count: number }) => t("issues.displayed", { from, to, count }),
      }}
      loading={loading}
      loadingLabel={t("project.loading")}
      emptyLabel={t("project.conversations.empty")}
      density="dense"
      ariaLabel={ariaLabel}
      testId={testId}
    />
  );
}
