import { useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import MergeTypeRoundedIcon from "@mui/icons-material/MergeTypeRounded";

import {
  IMPACTS, ITEM_STATUSES, SOURCES, URGENCIES, addBacklogItem, listBacklog, listBacklogRequests, makeBacklogRequest,
  type BacklogItem, type BacklogRequest, type ItemFilters,
} from "../../api/backlog";
import { refusalText } from "../../api/client";
import { StatTile } from "../../design-system/components/cards";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SearchField, SelectField, TextInputField } from "../../design-system/components/forms";
import { ActionBar, SelectionBar } from "../../design-system/components/toolbars";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { shortDate } from "../../lib/workspace/format";
import { useAuth } from "../auth/AuthProvider";
import SignInHint from "../shared/SignInHint";
import { useLoad } from "../shared/useLoad";
import BacklogItemDialog from "./BacklogItemDialog";
import BacklogItemPanel from "./BacklogItemPanel";
import BacklogRequestPanel from "./BacklogRequestPanel";
import { IMPACT_RANK, ITEM_STATE, REQUEST_STATE, URGENCY_RANK } from "./backlogFormat";

type ItemColumn = "title" | "status" | "urgency" | "impact" | "source" | "by" | "age";
type RequestColumn = "title" | "status" | "items" | "age";

/**
 * **A project's backlog** (JSW-35, `/projects/<slug>/backlog`): findings and requests, collected (anyone signed in
 * adds), triaged, merged or rejected, combined into a request for the assigner (staff), each with its history. The list
 * filters by status, urgency, impact, source and text, and sorts by urgency, impact and age; `?item=<id>` or
 * `?request=<id>` opens its panel beside the list.
 */
export default function BacklogTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const session = useAuth().session;
  const staff = session?.is_staff === true;
  const signedIn = session?.authenticated === true;
  const username = session?.username ?? "";
  const [params, setParams] = useSearchParams();
  const [filters, setFilters] = useState<ItemFilters>({});
  const [version, setVersion] = useState(0);
  const [sort, setSort] = useState<DataTableSort<ItemColumn>>({ column: "age", direction: "desc" });
  const [requestSort, setRequestSort] = useState<DataTableSort<RequestColumn>>({ column: "age", direction: "desc" });
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [combining, setCombining] = useState(false);
  const [requestTitle, setRequestTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  const key = `${slug}:${JSON.stringify(filters)}:${version}`;
  const loaded = useLoad(() => Promise.all([listBacklog(slug, filters), listBacklogRequests(slug)]), `backlog:${key}`);
  const [kept, setKept] = useState<{ slug: string; items: BacklogItem[]; requests: BacklogRequest[]; counts: Record<string, number> } | null>(null);
  if (loaded.data !== undefined && (kept === null || kept.items !== loaded.data[0].items)) {
    setKept({ slug, items: loaded.data[0].items, requests: loaded.data[1].requests, counts: loaded.data[0].counts });
  }
  const shown = kept?.slug === slug ? kept : null;
  const items = shown?.items ?? [];
  const requests = shown?.requests ?? [];
  const itemId = Number(params.get("item") ?? "") || null;
  const requestId = Number(params.get("request") ?? "") || null;
  const reload = () => setVersion((v) => v + 1);
  const open = (kind: "item" | "request" | null, id?: number) => setParams(kind === null ? {} : { [kind]: String(id) });
  const setFilter = (field: keyof ItemFilters, value: string) => setFilters((before) => ({ ...before, [field]: value }));
  const filtered = Object.values(filters).some((v) => v !== undefined && v !== "");
  const pickedIds = items.filter((item) => picked.has(String(item.id)) && item.status === "triaged").map((item) => item.id);
  const age = (v: string) => shortDate(v, i18n.language);

  const columns: DataTableColumn<BacklogItem, ItemColumn>[] = [
    { id: "title", header: t("backlog.fields.title"), dir: "auto", render: (item) => <Box component="span" sx={{ overflowWrap: "anywhere" }}>{item.title}</Box> },
    { id: "status", header: t("backlog.fields.status"), render: (item) => <StateBadge state={ITEM_STATE[item.status]} label={t(`backlog.status.${item.status}`)} size="small" testId={`backlog-row-status-${item.id}`} /> },
    { id: "urgency", header: t("backlog.fields.urgency"), sortable: true, sortValue: (item) => URGENCY_RANK[item.urgency], render: (item) => t(`backlog.urgency.${item.urgency}`) },
    { id: "impact", header: t("backlog.fields.impact"), sortable: true, sortValue: (item) => IMPACT_RANK[item.impact], render: (item) => t(`backlog.impact.${item.impact}`) },
    { id: "source", header: t("backlog.fields.source"), render: (item) => t(`backlog.source.${item.source}`) },
    { id: "by", header: t("backlog.fields.by"), dir: "auto", render: (item) => item.by },
    { id: "age", header: t("backlog.fields.created"), sortable: true, firstDirection: "desc", sortValue: (item) => item.created, dir: "ltr", render: (item) => age(item.created) },
  ];
  const requestColumns: DataTableColumn<BacklogRequest, RequestColumn>[] = [
    { id: "title", header: t("backlog.fields.title"), dir: "auto", render: (req) => req.title },
    { id: "status", header: t("backlog.fields.status"), render: (req) => <StateBadge state={REQUEST_STATE[req.status]} label={req.waiting_for_reply ? t("backlog.request.waitingTitle") : t(`backlog.requestStatus.${req.status}`)} size="small" testId={`backlog-request-row-status-${req.id}`} /> },
    { id: "items", header: t("backlog.request.items"), render: (req) => req.items.length },
    { id: "age", header: t("backlog.fields.created"), sortable: true, firstDirection: "desc", sortValue: (req) => req.created, dir: "ltr", render: (req) => age(req.created) },
  ];
  const panel = itemId !== null
    ? <BacklogItemPanel key={`item-${itemId}`} slug={slug} id={itemId} items={items} staff={staff} username={username} onChanged={reload}
        onOpenItem={(id) => open("item", id)} onOpenRequest={(id) => open("request", id)} onClose={() => open(null)} />
    : requestId !== null
      ? <BacklogRequestPanel key={`request-${requestId}`} slug={slug} id={requestId} items={items} staff={staff} onChanged={reload}
          onOpenItem={(id) => open("item", id)} onClose={() => open(null)} />
      : null;

  return (
    <Box sx={{ display: "grid", gap: 3, gridTemplateColumns: { xs: "1fr", lg: panel === null ? "1fr" : "minmax(0, 3fr) minmax(360px, 2fr)" }, alignItems: "start" }}>
      <Stack sx={{ gap: 2, minWidth: 0 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("backlog.intro")}</Typography>
        <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))" }} data-testid="backlog-counts">
          {ITEM_STATUSES.map((status) => (
            <StatTile key={status} label={t(`backlog.status.${status}`)} value={shown?.counts[status] ?? "—"}
              onOpen={() => setFilter("status", filters.status === status ? "" : status)} testId={`backlog-count-${status}`} />
          ))}
        </Box>
        {loaded.error !== undefined && <InlineAlert severity="error" testId="backlog-error">{t("backlog.error")}</InlineAlert>}
        {error !== null && (
          <InlineAlert severity="error" title={t("backlog.refused")} testId="backlog-refused">
            <span dir="auto">{error}</span>
          </InlineAlert>
        )}
        <DataTable<BacklogItem, ItemColumn>
          columns={columns}
          rows={items}
          rowId={(item) => String(item.id)}
          sort={sort}
          onSort={(column, direction) => setSort({ column, direction })}
          hint={t("backlog.tableHint")}
          picks={staff ? {
            picked,
            onChange: setPicked,
            selectAllLabel: t("backlog.selectAll"),
            pickLabel: (item) => t("backlog.pick", { title: item.title }),
            canPick: (item) => item.status === "triaged",
          } : undefined}
          onRowClick={(item) => open("item", item.id)}
          loading={shown === null && loaded.loading}
          loadingLabel={t("backlog.loading")}
          emptyLabel={t("backlog.empty")}
          noMatchLabel={t("backlog.noMatch")}
          filtered={filtered}
          density="dense"
          toolbar={
            <Stack sx={{ gap: 1 }}>
              <ActionBar testId="backlog-actions" ariaLabel={t("backlog.actionsLabel")}>
                <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setAdding(true)} disabled={!signedIn} data-testid="backlog-add">
                  {t("backlog.actions.add")}
                </Button>
              </ActionBar>
              <SignInHint text={t("backlog.signInAdd")} testId="backlog-sign-in-hint" />
              {pickedIds.length > 0 && (
                <SelectionBar
                  count={pickedIds.length}
                  countLabel={t("backlog.picked", { count: pickedIds.length })}
                  onClear={() => setPicked(new Set())}
                  clearLabel={t("backlog.clearPicks")}
                  actions={
                    <Button size="small" variant="contained" startIcon={<MergeTypeRoundedIcon />} onClick={() => { setRequestTitle(""); setCombining(true); }} data-testid="backlog-combine">
                      {t("backlog.actions.combine")}
                    </Button>
                  }
                  testId="backlog-selection"
                  rootTestId="backlog-selection"
                />
              )}
            </Stack>
          }
          filters={
            <Stack direction="row" sx={{ gap: 1.5, flexWrap: "wrap", alignItems: "center" }}>
              <Box sx={{ minWidth: 220, flexGrow: 1 }}>
                <SearchField label={t("backlog.search")} value={filters.q ?? ""} onChange={(q) => setFilter("q", q)} clearLabel={t("backlog.clearSearch")} fullWidth testId="backlog-search" />
              </Box>
              {([["status", ITEM_STATUSES], ["urgency", URGENCIES], ["impact", IMPACTS], ["source", SOURCES]] as const).map(([field, values]) => (
                <Box key={field} sx={{ minWidth: 140 }}>
                  <SelectField
                    label={t(`backlog.fields.${field}`)}
                    value={filters[field] ?? ""}
                    onChange={(value) => setFilter(field, value)}
                    emptyOption={t("backlog.any")}
                    options={values.map((v) => ({ value: v, label: t(`backlog.${field}.${v}`) }))}
                    fullWidth
                    testId={`backlog-filter-${field}`}
                  />
                </Box>
              ))}
            </Stack>
          }
          ariaLabel={t("backlog.itemsLabel")}
          testId="backlog-items"
        />
        <Typography variant="h6" component="h2">{t("backlog.requests.title")}</Typography>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("backlog.requests.intro")}</Typography>
        <DataTable<BacklogRequest, RequestColumn>
          columns={requestColumns}
          rows={requests}
          rowId={(req) => String(req.id)}
          sort={requestSort}
          onSort={(column, direction) => setRequestSort({ column, direction })}
          hint={t("common.sortHint")}
          onRowClick={(req) => open("request", req.id)}
          loading={shown === null && loaded.loading}
          loadingLabel={t("backlog.loading")}
          emptyLabel={t("backlog.requests.empty")}
          density="dense"
          ariaLabel={t("backlog.requests.title")}
          testId="backlog-requests"
        />
      </Stack>
      {panel !== null && <Box sx={{ position: { lg: "sticky" }, top: { lg: 0 }, border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden", minWidth: 0 }}>{panel}</Box>}
      {adding && (
        <BacklogItemDialog
          open
          onSave={(fields) => addBacklogItem(slug, fields).then((item) => {
            reload();
            open("item", item.id);
          })}
          onClose={() => setAdding(false)}
          testId="backlog-add-dialog"
        />
      )}
      <FormDialog
        open={combining}
        onClose={() => setCombining(false)}
        onSubmit={() => {
          setCombining(false);
          setError(null);
          makeBacklogRequest(slug, pickedIds, requestTitle.trim()).then(
            (req) => {
              setPicked(new Set());
              reload();
              open("request", req.id);
            },
            (cause: unknown) => setError(refusalText(cause)),
          );
        }}
        title={t("backlog.combine.title")}
        submitLabel={t("backlog.combine.submit")}
        cancelLabel={t("register.cancel")}
        submitDisabled={requestTitle.trim() === ""}
        testId="backlog-combine-dialog"
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{t("backlog.combine.intro", { count: pickedIds.length })}</Typography>
        <TextInputField label={t("backlog.request.titleLabel")} value={requestTitle} onChange={setRequestTitle} dir="auto" testId="backlog-combine-title" />
      </FormDialog>
    </Box>
  );
}
