import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";

import { refusalText } from "../../api/client";
import type { Instance, InstanceConflict, Instances, InstanceState } from "../../api/types";
import { getInstances, refreshInstances } from "../../api/workspace";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { ExpandableRow, KeyValueList, type ExpandableRowTone } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { useLoad } from "../shared/useLoad";

/** How often a refresh that is still waiting is asked about again. */
export const INSTANCES_POLL_MS = 3000;

const STATE_BADGE: Record<InstanceState, StateBadgeState> = {
  running: "running",
  stopped: "idle",
  absent: "idle",
  stale: "waiting",
  no_stack: "cancelled",
  error: "failed",
};
const STATE_TONE: Record<InstanceState, ExpandableRowTone> = {
  running: "success",
  stopped: "neutral",
  absent: "neutral",
  stale: "warning",
  no_stack: "neutral",
  error: "error",
};

/**
 * **A project's instances** (onboarding slice 5a): each issue worktree's instance of the project's `./stack`, its N
 * from the issue key (the plugin's `instance.sh`), and what `./stack status` said when it was last read. The server
 * reads them every 15 minutes; staff can ask for a read now. Read only: starting and stopping come next (JSW-7).
 */
export default function InstancesTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const loaded = useLoad(() => getInstances(slug), `instances:${slug}`);
  // A newer answer than the first load (a refresh asked for, a poll), kept only for this project.
  const [latest, setLatestState] = useState<{ slug: string; data: Instances } | null>(null);
  const setData = (next: Instances) => setLatestState({ slug, data: next });
  const data = latest?.slug === slug ? latest.data : (loaded.data ?? null);
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const refreshing = data?.refreshing ?? false;

  useEffect(() => {
    if (!refreshing) return;
    const timer = setInterval(() => {
      getInstances(slug).then((next) => setLatestState({ slug, data: next }), () => undefined);
    }, INSTANCES_POLL_MS);
    return () => clearInterval(timer);
  }, [refreshing, slug]);

  const refresh = async () => {
    setBusy(true);
    setRefused(null);
    try {
      setData(await refreshInstances(slug));
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  if (loaded.error !== undefined && data === null) return <InlineAlert severity="error" testId="instances-error">{t("instances.error")}</InlineAlert>;
  if (data === null) return <LoadingLine testId="instances-loading">{t("instances.loading")}</LoadingLine>;

  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

  return (
    <Box component="section" aria-labelledby="instances-title" data-testid="instances">
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 1 }}>
        <Typography variant="h6" component="h2" id="instances-title">{t("instances.title")}</Typography>
        {refreshing && <StateBadge state="running" label={t("instances.refreshing")} testId="instances-refreshing" />}
        <Box sx={{ flexGrow: 1 }} />
        {staff && (
          <Button variant="outlined" startIcon={<RefreshRoundedIcon />} onClick={() => void refresh()} disabled={busy || refreshing} data-testid="instances-refresh">
            {t("instances.refresh")}
          </Button>
        )}
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("instances.intro")}</Typography>
      <Typography variant="caption" component="p" sx={{ color: "text.secondary", mb: 2 }} data-testid="instances-read">
        {data.synced_at === null ? t("instances.neverRead") : t("instances.read", { when: when(data.synced_at) })}
      </Typography>
      {refused !== null && (
        <InlineAlert severity="error" title={t("instances.refused")} testId="instances-refused">
          <span dir="auto">{refused}</span>
        </InlineAlert>
      )}
      {!data.has_stack && (
        <InlineAlert severity="info" testId="instances-no-stack">{t("instances.noProjectStack")}</InlineAlert>
      )}
      {data.instances.length === 0 ? (
        <Typography sx={{ color: "text.secondary", mt: 1 }} data-testid="instances-empty">{t("instances.empty")}</Typography>
      ) : (
        <Stack sx={{ gap: 1, mt: 1 }}>
          {data.instances.map((instance) => <InstanceRow key={instance.id} instance={instance} when={when} />)}
        </Stack>
      )}
    </Box>
  );
}

function InstanceRow({ instance, when }: { instance: Instance; when: (v: string) => string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const testId = `instance-${instance.issue_key || instance.id}`;
  const urls = Object.entries(instance.urls);
  const conflictTone: ExpandableRowTone | null = instance.conflicts.length > 0 ? "warning" : null;
  return (
    <ExpandableRow
      badge={instance.n ?? "?"}
      title={<span dir="ltr">{instance.issue_key || instance.worktree_path}</span>}
      meta={
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
          <StateBadge state={STATE_BADGE[instance.state]} label={t(`instances.state.${instance.state}`)} size="small" testId={`${testId}-state`} />
          {instance.conflicts.map((c) => (
            <StateBadge key={c.kind} state="waiting" label={t(`instances.conflict.${c.kind}`)} size="small" testId={`${testId}-conflict-${c.kind}`} />
          ))}
        </Stack>
      }
      preview={<span dir="ltr">{instance.branch || instance.worktree_path}</span>}
      tone={conflictTone ?? STATE_TONE[instance.state]}
      expanded={open}
      onChange={setOpen}
      testId={testId}
    >
      <Stack sx={{ gap: 1.5 }}>
        <Typography variant="body2" data-testid={`${testId}-explain`}>{t(`instances.explain.${instance.state}`, { n: instance.n })}</Typography>
        {instance.conflicts.map((c) => (
          <InlineAlert key={c.kind} severity="warning" testId={`${testId}-conflict-${c.kind}-detail`}>
            <span dir="auto">{conflictText(t, instance, c)}</span>
          </InlineAlert>
        ))}
        <KeyValueList
          rows={[
            { id: "worktree", label: t("instances.fields.worktree"), value: instance.worktree_path, dir: "ltr" },
            { id: "branch", label: t("instances.fields.branch"), value: instance.branch || "—", dir: "ltr" },
            { id: "home", label: t("instances.fields.home"), value: instance.home || "—", dir: "ltr" },
            { id: "owner", label: t("instances.fields.owner"), value: instance.owner || t("instances.noOwner"), dir: "ltr" },
            {
              id: "urls",
              label: t("instances.fields.urls"),
              value: urls.length === 0 ? t("instances.noUrls") : (
                <Stack component="span" sx={{ gap: 0.5 }}>
                  {urls.map(([label, url]) => (
                    <span key={label}>{label}: <a href={url} target="_blank" rel="noreferrer">{url}</a></span>
                  ))}
                </Stack>
              ),
              dir: "ltr",
            },
            { id: "checked", label: t("instances.fields.checked"), value: when(instance.checked_at), dir: "ltr" },
          ]}
          testId={`${testId}-facts`}
        />
        {instance.status_text !== "" && (
          <Box>
            <Typography variant="subtitle2" component="h4">
              {instance.status_exit === null ? t("instances.reportNoExit") : t("instances.report", { code: instance.status_exit })}
            </Typography>
            <Box
              component="pre"
              dir="ltr"
              data-testid={`${testId}-report`}
              sx={{ m: 0, mt: 0.5, fontFamily: "monospace", fontSize: "caption.fontSize", whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 360, overflowY: "auto" }}
            >
              {instance.status_text}
            </Box>
          </Box>
        )}
      </Stack>
    </ExpandableRow>
  );
}

function conflictText(t: ReturnType<typeof useTranslation>["t"], instance: Instance, c: InstanceConflict) {
  if (c.kind === "shares_n") return t("instances.conflictDetail.shares_n", { n: instance.n, others: c.with.join(", ") });
  return t("instances.conflictDetail.held", { n: instance.n, owner: c.with });
}
