import { useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import LabelOutlinedIcon from "@mui/icons-material/LabelOutlined";
import MergeTypeRoundedIcon from "@mui/icons-material/MergeTypeRounded";

import {
  IMPACTS, ITEM_STATUSES, SOURCES, URGENCIES, addBacklogItem, listBacklog, listBacklogRequests, listBacklogTags,
  makeBacklogRequest, type BacklogItem, type BacklogItemDetail, type BacklogRequest, type BacklogTag, type ItemFilters,
} from "../../api/backlog";
import { ApiError, refusalText } from "../../api/client";
import { StatTile } from "../../design-system/components/cards";
import { FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { SearchField, SelectField, TextInputField } from "../../design-system/components/forms";
import { ActionBar, FilterChips, SelectionBar } from "../../design-system/components/toolbars";
import { DEFAULT_TABLE_PAGE_SIZE } from "../../design-system/components/tables";
import { DataTable, type DataTableColumn, type DataTableSort } from "../../design-system/patterns/tables";
import { shortDate } from "../../lib/workspace/format";
import { useAuth } from "../auth/AuthProvider";
import SignInHint from "../shared/SignInHint";
import { useLoad } from "../shared/useLoad";
import BacklogItemDialog from "./BacklogItemDialog";
import BacklogItemPanel from "./BacklogItemPanel";
import BacklogRequestPanel from "./BacklogRequestPanel";
import BacklogTagsDialog from "./BacklogTagsDialog";
import ItemTags from "./ItemTags";
import { IMPACT_RANK, ITEM_STATE, REQUEST_STATE, URGENCY_RANK } from "./backlogFormat";

type ItemColumn = "title" | "status" | "urgency" | "impact" | "source" | "by" | "age";
type RequestColumn = "title" | "status" | "items" | "age";
/** What the combine dialog makes a request of: the items, how many of them are new (triaged on the way), and how many
 * shown ones stay out (planned, merged, in a request already). */
type Batch = { ids: number[]; fresh: number; left: number };

/**
 * **A project's backlog** (JSW-35, `/projects/<slug>/backlog`): findings and requests, collected (anyone signed in
 * adds), triaged, merged or rejected, combined into a request for the assigner (staff), each with its history. The list
 * filters by status, urgency, impact, source, text and tags, and sorts by urgency, impact and age; `?item=<id>` or
 * `?request=<id>` opens its panel beside the list. **Tags** (backlog 1020): the filter keeps the items that have all of
 * the ones picked, in the address (`?tag=chat&tag=runs`), each with how many open items it has; a filtered list becomes
 * a request in one step, its new items triaged on the way. The items are paged: a backlog holds a thousand.
 */
export default function BacklogTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const session = useAuth().session;
  const staff = session?.is_staff === true;
  const [params, setParams] = useSearchParams();
  const [filters, setFilters] = useState<ItemFilters>({});
  const [version, setVersion] = useState(0);
  const [sort, setSort] = useState<DataTableSort<ItemColumn>>({ column: "age", direction: "desc" });
  const [paged, setPaged] = useState({ of: "", page: 0 });
  const [rowsPerPage, setRowsPerPage] = useState(DEFAULT_TABLE_PAGE_SIZE);
  const [requestSort, setRequestSort] = useState<DataTableSort<RequestColumn>>({ column: "age", direction: "desc" });
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [managing, setManaging] = useState(false);
  const [combining, setCombining] = useState<Batch | null>(null);
  const [requestTitle, setRequestTitle] = useState("");
  const [error, setError] = useState<string | null>(null);
  // The address's tags, held here from the click on: the router moves in a transition, so a second quick click would
  // otherwise start from the address before the first.
  const inAddress = params.getAll("tag");
  const [tagPick, setTagPick] = useState({ address: inAddress.join(), tags: inAddress });
  if (tagPick.address !== inAddress.join()) setTagPick({ address: inAddress.join(), tags: inAddress });
  const pickedTags = tagPick.tags;
  const key = `${slug}:${JSON.stringify([filters, pickedTags])}:${version}`;
  const loaded = useLoad(
    () => Promise.all([listBacklog(slug, pickedTags.length > 0 ? { ...filters, tag: pickedTags } : filters), listBacklogRequests(slug), listBacklogTags(slug)]),
    `backlog:${key}`,
  );
  const [read, setRead] = useState<typeof loaded.data>(undefined);
  const [kept, setKept] = useState<{ slug: string; items: BacklogItem[]; requests: BacklogRequest[]; counts: Record<string, number>; tags: BacklogTag[] } | null>(null);
  if (loaded.data !== undefined && read !== loaded.data) {
    setRead(loaded.data);
    setKept({ slug, items: loaded.data[0].items, requests: loaded.data[1].requests, counts: loaded.data[0].counts, tags: loaded.data[2].tags });
  }
  const shown = kept?.slug === slug ? kept : null;
  const items = shown?.items ?? [];
  const requests = shown?.requests ?? [];
  const tags = shown?.tags ?? [];
  const itemId = Number(params.get("item") ?? "") || null;
  const requestId = Number(params.get("request") ?? "") || null;
  // A page is of one list: another filter or sort starts at the first.
  const pageOf = JSON.stringify([filters, pickedTags, sort]);
  const reload = () => setVersion((v) => v + 1);
  // The address holds the open panel and the tags filtered by: each changes alone.
  const at = (panelOf: [string, string][], tagged: string[]) => new URLSearchParams([...tagged.map((tag): [string, string] => ["tag", tag]), ...panelOf]);
  const open = (kind: "item" | "request" | null, id?: number) => setParams(at(kind === null ? [] : [[kind, String(id)]], pickedTags));
  const pickTags = (next: string[]) => {
    setTagPick((before) => ({ ...before, tags: next }));
    setParams(at([...params].filter(([name]) => name !== "tag"), next), { replace: true });
  };
  const setFilter = (field: keyof ItemFilters, value: string) => setFilters((before) => ({ ...before, [field]: value }));
  const filtered = pickedTags.length > 0 || Object.values(filters).some((v) => v !== undefined && v !== "");
  const pickedIds = items.filter((item) => picked.has(String(item.id)) && item.status === "triaged").map((item) => item.id);
  const takeable = items.filter((item) => item.status === "new" || item.status === "triaged");
  const combine = (batch: Batch) => {
    setRequestTitle(pickedTags.join(", "));
    setCombining(batch);
  };
  // The row says so at once; the list, its counts and the filter are read again behind it.
  const tagged = (next: BacklogItemDetail) => {
    setKept((before) => before && { ...before, items: before.items.map((item) => (item.id === next.id ? { ...item, tags: next.tags } : item)) });
    reload();
  };
  const tagsChanged = (next: BacklogTag[], moved?: { from: string; to: string | null }) => {
    setKept((before) => before && { ...before, tags: next });
    if (moved !== undefined && pickedTags.includes(moved.from)) {
      pickTags([...new Set(pickedTags.flatMap((tag) => (tag !== moved.from ? [tag] : moved.to === null ? [] : [moved.to])))]);
    }
    reload();
  };
  // A tag the address names and the list hasn't (renamed since, or removed) is shown too, so it can be taken off.
  const chips = [...tags.map((tag) => ({ value: tag.name, label: tag.name, count: tag.open })),
    ...pickedTags.filter((name) => !tags.some((tag) => tag.name === name)).map((name) => ({ value: name, label: name }))];
  const age = (v: string) => shortDate(v, i18n.language);

  const columns: DataTableColumn<BacklogItem, ItemColumn>[] = [
    {
      id: "title", header: t("backlog.fields.title"), dir: "auto", wrap: true,
      render: (item) => (
        <Box component="span" sx={{ display: "block", minWidth: 280, overflowWrap: "anywhere" }}>
          {item.title}{" "}
          <ItemTags slug={slug} item={item} tags={tags} staff={staff} onChanged={tagged} onManage={() => setManaging(true)} testId={`backlog-row-tags-${item.id}`} />
        </Box>
      ),
    },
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
    ? <BacklogItemPanel key={`item-${itemId}`} slug={slug} id={itemId} items={items} tags={tags} listVersion={version} staff={staff} onChanged={reload}
        onOpenItem={(id) => open("item", id)} onOpenRequest={(id) => open("request", id)} onManageTags={() => setManaging(true)} onClose={() => open(null)} />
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
        {loaded.error !== undefined && (
          <InlineAlert severity="error" testId="backlog-error">
            {t("backlog.error")}
            {/* A filter it doesn't take (a tag that is gone): its own words say which. */}
            {loaded.error instanceof ApiError && loaded.error.status === 400 && <> <span dir="auto">{refusalText(loaded.error)}</span></>}
          </InlineAlert>
        )}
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
          paging={{
            page: paged.of === pageOf ? paged.page : 0,
            rowsPerPage,
            onPageChange: (page) => setPaged({ of: pageOf, page }),
            onRowsPerPageChange: (rows) => {
              setRowsPerPage(rows);
              setPaged({ of: pageOf, page: 0 });
            },
            labelRowsPerPage: t("issues.rowsPerPage"),
          }}
          toolbar={
            <Stack sx={{ gap: 1 }}>
              <ActionBar testId="backlog-actions" ariaLabel={t("backlog.actionsLabel")}>
                <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setAdding(true)} disabled={!staff} data-testid="backlog-add">
                  {t("backlog.actions.add")}
                </Button>
                {staff && (
                  <Button size="small" variant="outlined" startIcon={<LabelOutlinedIcon />} onClick={() => setManaging(true)} data-testid="backlog-tags-manage">
                    {t("backlog.tags.manage")}
                  </Button>
                )}
                {/* A filter that was refused leaves the list from before on the page: not what a request would be of. */}
                {staff && filtered && pickedIds.length === 0 && takeable.length > 0 && (
                  <Button size="small" variant="outlined" startIcon={<MergeTypeRoundedIcon />} disabled={loaded.loading || loaded.error !== undefined} data-testid="backlog-combine-shown"
                    onClick={() => combine({ ids: takeable.map((item) => item.id), fresh: takeable.filter((item) => item.status === "new").length, left: items.length - takeable.length })}>
                    {t("backlog.actions.combineShown", { count: takeable.length })}
                  </Button>
                )}
              </ActionBar>
              <SignInHint text={t("backlog.signInAdd")} testId="backlog-sign-in-hint" />
              {pickedIds.length > 0 && (
                <SelectionBar
                  count={pickedIds.length}
                  countLabel={t("backlog.picked", { count: pickedIds.length })}
                  onClear={() => setPicked(new Set())}
                  clearLabel={t("backlog.clearPicks")}
                  actions={
                    <Button size="small" variant="contained" startIcon={<MergeTypeRoundedIcon />} onClick={() => combine({ ids: pickedIds, fresh: 0, left: 0 })} data-testid="backlog-combine">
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
            <Stack sx={{ gap: 1.5 }}>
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
              {chips.length > 0 && (
                <FilterChips value={pickedTags} onChange={pickTags} options={chips} countLabel={t("backlog.tags.openItems")} ariaLabel={t("backlog.tags.filter")} testId="backlog-filter-tags" />
              )}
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
          tags={tags}
          startTags={pickedTags.filter((name) => tags.some((tag) => tag.name === name))}
          onSave={(fields) => addBacklogItem(slug, fields).then((item) => {
            reload();
            open("item", item.id);
          })}
          onClose={() => setAdding(false)}
          testId="backlog-add-dialog"
        />
      )}
      {managing && <BacklogTagsDialog slug={slug} tags={tags} onChanged={tagsChanged} onClose={() => setManaging(false)} />}
      {combining !== null && <FormDialog
        open
        onClose={() => setCombining(null)}
        onSubmit={() => {
          setCombining(null);
          setError(null);
          makeBacklogRequest(slug, combining.ids, requestTitle.trim(), combining.fresh > 0).then(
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
        <Typography variant="body2" sx={{ mb: 2 }}>{t("backlog.combine.intro", { count: combining.ids.length })}</Typography>
        {combining.fresh > 0 && <Typography variant="body2" sx={{ mb: 2 }} data-testid="backlog-combine-fresh">{t("backlog.combine.fresh", { count: combining.fresh })}</Typography>}
        {combining.left > 0 && <Typography variant="body2" sx={{ mb: 2 }} data-testid="backlog-combine-left">{t("backlog.combine.left", { count: combining.left })}</Typography>}
        <TextInputField label={t("backlog.request.titleLabel")} value={requestTitle} onChange={setRequestTitle} dir="auto" testId="backlog-combine-title" />
      </FormDialog>}
    </Box>
  );
}
