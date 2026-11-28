import { useEffect, useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";

import { refusalText } from "../../api/client";
import type { ProjectResources, ResourceCheckRow, ResourceSummary, WorkspaceResources } from "../../api/types";
import { getResources, refreshResources } from "../../api/workspace";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { DataTable, type DataTableColumn } from "../../design-system/patterns/tables";
import { useIsStaff } from "../auth/AuthProvider";
import ScreenHeader from "../shared/ScreenHeader";
import { useLoad } from "../shared/useLoad";
import { useEventRefresh, useStreamState } from "../shared/useEventRefresh";

/** After staff ask for a read, the page waits for each project's `instances.refreshed` (the reads run in Dagster), at
 * most this many periods; while the event stream is down it asks again each period instead. */
export const RESOURCES_POLL_MS = 3000;
export const RESOURCES_POLLS = 20;

type Verdict = "ok" | "clash" | "error" | "none" | "unchecked";
const VERDICT_BADGE: Record<Verdict, StateBadgeState> = { ok: "done", clash: "failed", error: "failed", none: "idle", unchecked: "idle" };

const fails = (p: ProjectResources): ResourceCheckRow[] => (p.check?.rows ?? []).filter((r) => r.status === "FAIL");
const verdict = (p: ProjectResources): Verdict => {
  if (p.conf === "" && p.checked_at !== null) return "none";
  if (p.check === null || p.check === undefined) return "unchecked";
  if (p.check.error !== undefined) return "error";
  return fails(p).length > 0 ? "clash" : "ok";
};
const range = (r: [number, number] | null) => (r === null ? "—" : `${r[0]}–${r[1]}`);
const mono = (text: string) => <Box component="span" dir="ltr" sx={{ fontFamily: "monospace" }}>{text}</Box>;

type Column = "project" | "check" | "prefix" | "instances" | "block" | "per" | "subnet" | "claimed" | "main";

/**
 * `/resources` — **what every project's instances claim on this machine** (onboarding slice 5c): each registered
 * project's `stack.d/resources.conf` (name prefix, instance range, port block, subnet), the N's its worktrees hold
 * with their ports, and the plugin's `stack-resources.sh check` of it against every other stack and the host. The
 * app judges nothing itself: a clash is the check's FAIL row, shown as it says it.
 */
export default function ResourcesMain() {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const loaded = useLoad(getResources, "resources");
  const [latest, setLatest] = useState<WorkspaceResources | null>(null);
  const data = latest ?? loaded.data ?? null;
  const [polls, setPolls] = useState(0);
  // The projects whose read was asked for and hasn't said it is done (`instances.refreshed`).
  const [waiting, setWaiting] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const stream = useStreamState();
  // Checking until every project asked says its read is done, or the periods run out.
  const checking = polls > 0 && waiting.length > 0;

  useEffect(() => {
    if (!checking) return;
    const timer = setTimeout(() => {
      if (stream === "down") getResources().then(setLatest, () => undefined);  // the fallback poll: only while the stream is down
      setPolls((left) => left - 1);
    }, RESOURCES_POLL_MS);
    return () => clearTimeout(timer);
  }, [checking, polls, stream]);

  // A project's read done, or its check's verdict changed: read the page again (JSW-42).
  useEventRefresh(
    (event) => event.type === "instances.refreshed" || event.type === "project.resources_checked",
    (events) => {
      void getResources().then(setLatest, () => undefined);
      const done = new Set(events.filter((e) => e.type === "instances.refreshed").map((e) => e.project_slug));
      if (done.size === 0) return;
      setWaiting((before) => before.filter((slug) => !done.has(slug)));
    },
    { active: false, fallbackMs: RESOURCES_POLL_MS },
  );

  const refresh = async () => {
    setBusy(true);
    setRefused(null);
    try {
      const asked = await refreshResources();
      setLatest(asked);
      setWaiting(asked.asked);
      setPolls(asked.asked.length > 0 ? RESOURCES_POLLS : 0);
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const projects = (data?.projects ?? []).filter((p) => p.conf !== "" || p.checked_at === null);
  const withoutConf = (data?.projects ?? []).filter((p) => p.conf === "" && p.checked_at !== null);
  const flagged = projects.filter((p) => verdict(p) === "clash" || verdict(p) === "error");

  const columns: DataTableColumn<ProjectResources, Column>[] = [
    { id: "project", header: t("resources.columns.project"), dir: "auto", render: (p) => p.name },
    {
      id: "check",
      header: t("resources.columns.check"),
      render: (p) => {
        const v = verdict(p);
        return <StateBadge state={VERDICT_BADGE[v]} label={t(`resources.verdict.${v}`)} size="small" testId={`resources-verdict-${p.slug}`} />;
      },
    },
    { id: "prefix", header: t("resources.columns.prefix"), dir: "ltr", render: (p) => mono(p.summary?.name_prefix || "—") },
    { id: "instances", header: t("resources.columns.instances"), dir: "ltr", render: (p) => range(p.summary?.instances ?? null) },
    { id: "block", header: t("resources.columns.block"), dir: "ltr", render: (p) => mono(range(p.summary?.block ?? null)) },
    { id: "per", header: t("resources.columns.per"), align: "end", render: (p) => p.summary?.ports_per_instance ?? "—" },
    { id: "subnet", header: t("resources.columns.subnet"), dir: "ltr", render: (p) => mono(p.summary?.subnet || "—") },
    {
      id: "claimed",
      header: t("resources.columns.claimed"),
      dir: "ltr",
      render: (p) =>
        p.instances.length === 0 ? "—" : (
          <Stack component="span" sx={{ gap: 0.25 }}>
            {p.instances.map((i) => (
              <span key={`${i.n}-${i.issue_key}`}>
                {`${i.n} · ${i.issue_key}`}
                {i.ports !== null && <Box component="span" sx={{ color: "text.secondary", fontFamily: "monospace" }}>{` ${range(i.ports)}`}</Box>}
              </span>
            ))}
          </Stack>
        ),
    },
    { id: "main", header: t("resources.columns.main"), dir: "ltr", render: (p) => mainPorts(p.summary) },
  ];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <ScreenHeader
        title={t("pages.resources")}
        subtitle={t("resources.intro")}
        actions={
          staff ? (
            <Button variant="outlined" startIcon={<RefreshRoundedIcon />} onClick={() => void refresh()} disabled={busy || checking} data-testid="resources-refresh">
              {checking ? t("resources.refreshing") : t("resources.refresh")}
            </Button>
          ) : undefined
        }
      />
      {loaded.error !== undefined && data === null && <InlineAlert severity="error" testId="resources-error">{t("resources.error")}</InlineAlert>}
      {refused !== null && (
        <InlineAlert severity="error" title={t("resources.refused")} testId="resources-refused">
          <span dir="auto">{refused}</span>
        </InlineAlert>
      )}
      {flagged.map((p) => (
        <InlineAlert key={p.slug} severity="warning" title={t("resources.clashTitle", { name: p.name })} testId={`resources-clash-${p.slug}`}>
          <Stack component="span" sx={{ gap: 0.5 }}>
            {p.check?.error !== undefined && <span dir="auto">{p.check.error}</span>}
            {fails(p).map((r) => (
              <span key={r.name} dir="ltr">{`${r.name}: ${r.detail}`}</span>
            ))}
            <span>
              <RouterLink to={`/projects/${p.slug}/instances`}>{t("resources.openInstances")}</RouterLink>
            </span>
          </Stack>
        </InlineAlert>
      ))}
      <DataTable<ProjectResources, Column>
        columns={columns}
        rows={projects}
        rowId={(p) => p.slug}
        rowLink={(p) => ({ component: RouterLink, to: `/projects/${p.slug}/instances` })}
        linkColumn="project"
        loading={loaded.loading && data === null}
        loadingLabel={t("resources.loading")}
        emptyLabel={t("resources.empty")}
        density="dense"
        ariaLabel={t("pages.resources")}
        testId="resources-table"
      />
      {projects.some((p) => p.checked_at !== null) && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="resources-checked">
          {t("resources.checked", { when: when(projects.map((p) => p.checked_at ?? "").sort().at(-1) ?? "") })}
        </Typography>
      )}
      {data !== null && data.extra.length > 0 && (
        <Box component="section" aria-labelledby="resources-extra-title" data-testid="resources-extra">
          <Typography variant="h6" component="h2" id="resources-extra-title">{t("resources.extraTitle")}</Typography>
          <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("resources.extraIntro")}</Typography>
          <Stack sx={{ gap: 0.5 }}>
            {data.extra.map((x) => (
              <Typography key={x.conf} variant="body2" dir="ltr" sx={{ fontFamily: "monospace" }}>
                {x.summary === null
                  ? `${x.conf}: ${x.error}`
                  : `${x.summary.name_prefix} · ${range(x.summary.block)} · ${x.summary.subnet || "—"} · ${x.conf}`}
              </Typography>
            ))}
          </Stack>
        </Box>
      )}
      {withoutConf.length > 0 && (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="resources-without-conf">
          {t("resources.withoutConf", { names: withoutConf.map((p) => p.name).join(", ") })}
        </Typography>
      )}
    </Box>
  );
}

function mainPorts(summary: ResourceSummary | null) {
  const entries = Object.entries(summary?.main_ports ?? {});
  if (entries.length === 0) return "—";
  return (
    <Box component="span" sx={{ fontFamily: "monospace", color: "text.secondary" }}>
      {entries.map(([k, v]) => `${k.replace(/_PORT$/, "").toLowerCase()} ${v}`).join(", ")}
    </Box>
  );
}
