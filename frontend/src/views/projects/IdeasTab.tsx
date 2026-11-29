import { useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";

import { refusalText } from "../../api/client";
import { IDEA_STATUSES, addIdea, editIdea, listIdeas, type Idea, type IdeaCounts, type IdeaFilters } from "../../api/ideas";
import { StatTile } from "../../design-system/components/cards";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SearchField, SelectField } from "../../design-system/components/forms";
import { ActionBar } from "../../design-system/components/toolbars";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { shortDate } from "../../lib/workspace/format";
import { useIsStaff } from "../auth/AuthProvider";
import { IDEA_STATE } from "../shared/ideaFormat";
import SignInHint from "../shared/SignInHint";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";
import IdeaDialog from "./IdeaDialog";
import IdeaPanel from "./IdeaPanel";

type IdeaColumn = "title" | "status" | "open" | "questions" | "items" | "by" | "age";

/**
 * **A project's ideas** (JSW-53, `/projects/<slug>/ideas`): the stage before the backlog. A "what if" in the user's
 * words, explored, then promoted into backlog items, parked or dropped. The list counts them per status (a count
 * filters) and searches their text; `?idea=<id>` opens its panel beside the list. Staff add and change them. Live: the
 * project's `idea.*` events read the list again.
 */
export default function IdeasTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const [params, setParams] = useSearchParams();
  const [filters, setFilters] = useState<IdeaFilters>({});
  const [version, setVersion] = useState(0);
  const [sort, setSort] = useState<DataTableSort<IdeaColumn>>({ column: "age", direction: "desc" });
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loaded = useLoad(() => listIdeas(slug, filters), `ideas:${slug}:${JSON.stringify(filters)}:${version}`);
  const [kept, setKept] = useState<{ slug: string; ideas: Idea[]; counts: IdeaCounts } | null>(null);
  if (loaded.data !== undefined && (kept === null || kept.ideas !== loaded.data.ideas)) setKept({ slug, ...loaded.data });
  const shown = kept?.slug === slug ? kept : null;
  const ideaId = Number(params.get("idea") ?? "") || null;
  const reload = () => setVersion((v) => v + 1);
  const open = (id: number | null) => setParams(id === null ? {} : { idea: String(id) });
  const setFilter = (field: keyof IdeaFilters, value: string) => setFilters((before) => ({ ...before, [field]: value }));
  const filtered = Object.values(filters).some((v) => v !== undefined && v !== "");
  useEventRefresh(ofFamilies(["idea."], slug), reload, { active: false, fallbackMs: 60_000 });

  const columns: DataTableColumn<Idea, IdeaColumn>[] = [
    { id: "title", header: t("ideas.fields.title"), dir: "auto", render: (idea) => <Box component="span" sx={{ overflowWrap: "anywhere" }}>{idea.title}</Box> },
    { id: "status", header: t("ideas.fields.status"), render: (idea) => <StateBadge state={IDEA_STATE[idea.status]} label={t(`ideas.status.${idea.status}`)} size="small" testId={`ideas-row-status-${idea.id}`} /> },
    { id: "open", header: t("ideas.fields.openQuestions"), sortable: true, firstDirection: "desc", sortValue: (idea) => idea.open_questions, render: (idea) => idea.open_questions },
    { id: "questions", header: t("ideas.fields.questions"), render: (idea) => idea.questions },
    { id: "items", header: t("ideas.fields.items"), render: (idea) => idea.items },
    { id: "by", header: t("ideas.fields.by"), dir: "auto", render: (idea) => idea.by },
    { id: "age", header: t("ideas.fields.created"), sortable: true, firstDirection: "desc", sortValue: (idea) => idea.created, dir: "ltr", render: (idea) => shortDate(idea.created, i18n.language) },
  ];
  const panel = ideaId === null ? null : (
    <IdeaPanel key={`idea-${ideaId}`} slug={slug} id={ideaId} staff={staff} onChanged={reload} onOpenIdea={open} onClose={() => open(null)} />
  );

  return (
    <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", lg: panel === null ? "1fr" : "minmax(0, 3fr) minmax(360px, 2fr)" }, alignItems: "start" }}>
      <Stack sx={{ gap: 2, minWidth: 0 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("ideas.intro")}</Typography>
        <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))" }} data-testid="ideas-counts">
          {IDEA_STATUSES.map((status) => (
            <StatTile key={status} label={t(`ideas.status.${status}`)} value={shown?.counts[status] ?? "—"}
              onOpen={() => setFilter("status", filters.status === status ? "" : status)} testId={`ideas-count-${status}`} />
          ))}
        </Box>
        {loaded.error !== undefined && <InlineAlert severity="error" testId="ideas-error">{t("ideas.error")}</InlineAlert>}
        {error !== null && (
          <InlineAlert severity="error" title={t("ideas.linksRefused")} testId="ideas-refused">
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        <DataTable<Idea, IdeaColumn>
          columns={columns}
          rows={shown?.ideas ?? []}
          rowId={(idea) => String(idea.id)}
          sort={sort}
          onSort={(column, direction) => setSort({ column, direction })}
          hint={t("common.sortHint")}
          onRowClick={(idea) => open(idea.id)}
          loading={shown === null && loaded.loading}
          loadingLabel={t("ideas.loading")}
          emptyLabel={t("ideas.empty")}
          noMatchLabel={t("ideas.noMatch")}
          filtered={filtered}
          density="dense"
          toolbar={
            <Stack sx={{ gap: 1 }}>
              <ActionBar testId="ideas-actions" ariaLabel={t("ideas.actionsLabel")}>
                <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setAdding(true)} disabled={!staff} data-testid="ideas-add">
                  {t("ideas.actions.add")}
                </Button>
              </ActionBar>
              <SignInHint text={t("ideas.signIn")} testId="ideas-sign-in-hint" />
            </Stack>
          }
          filters={
            <Stack direction="row" sx={{ gap: 1.5, flexWrap: "wrap", alignItems: "center" }}>
              <Box sx={{ minWidth: 220, flexGrow: 1 }}>
                <SearchField label={t("ideas.search")} value={filters.q ?? ""} onChange={(q) => setFilter("q", q)} clearLabel={t("ideas.clearSearch")} fullWidth testId="ideas-search" />
              </Box>
              <Box sx={{ minWidth: 160 }}>
                <SelectField
                  label={t("ideas.fields.status")}
                  value={filters.status ?? ""}
                  onChange={(value) => setFilter("status", value)}
                  emptyOption={t("ideas.any")}
                  options={IDEA_STATUSES.map((s) => ({ value: s, label: t(`ideas.status.${s}`) }))}
                  fullWidth
                  testId="ideas-filter-status"
                />
              </Box>
            </Stack>
          }
          ariaLabel={t("ideas.listLabel")}
          testId="ideas-list"
        />
      </Stack>
      {panel !== null && <Box sx={{ position: { lg: "sticky" }, top: { lg: 0 }, border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden", minWidth: 0 }}>{panel}</Box>}
      {adding && (
        <IdeaDialog
          slug={slug}
          onSave={async (fields, links) => {
            const idea = await addIdea(slug, fields);
            setError(null);
            // The links name the new idea, so they follow it (a POST takes none). The idea is added either way: a
            // refused link is said on the tab, never by keeping the dialog open (a second Add would add it twice).
            if (Object.values(links).some((ids) => ids.length > 0)) {
              await editIdea(slug, idea.id, { links }).catch((cause: unknown) => setError(refusalText(cause)));
            }
            reload();
            open(idea.id);
          }}
          onClose={() => setAdding(false)}
          testId="ideas-add-dialog"
        />
      )}
    </Box>
  );
}
