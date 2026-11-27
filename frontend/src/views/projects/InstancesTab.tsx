import { useEffect, useState, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import DeleteForeverRoundedIcon from "@mui/icons-material/DeleteForeverRounded";
import DeleteOutlineRoundedIcon from "@mui/icons-material/DeleteOutlineRounded";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import { refusalText } from "../../api/client";
import { getIssueReview } from "../../api/review";
import type { Instance, InstanceAction, InstanceConflict, InstanceOp, InstanceOpLog, Instances, InstanceState } from "../../api/types";
import { getInstanceOpLog, getInstances, refreshInstances, requestInstanceOp } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { ExpandableRow, KeyValueList, type ExpandableRowTone } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import AssignerPanel from "./AssignerPanel";
import ExecutorRunPanel from "./ExecutorRunPanel";
import MergePanel from "./MergePanel";
import { landingLive } from "./landingState";
import ReviewerRunPanel from "./ReviewerRunPanel";
import { useLoad } from "../shared/useLoad";

/** How often the tab asks again while a read or an op is still going. */
export const INSTANCES_POLL_MS = 3000;

const ACTIONS: InstanceAction[] = ["start", "stop", "teardown", "wipe"];
const ACTION_ICON: Record<InstanceAction, ReactNode> = {
  start: <PlayArrowRoundedIcon />,
  stop: <StopRoundedIcon />,
  teardown: <DeleteOutlineRoundedIcon />,
  wipe: <DeleteForeverRoundedIcon />,
};
/** The actions that can't be undone, confirmed first. */
const DESTRUCTIVE = new Set<InstanceAction>(["teardown", "wipe"]);
const STATE_BADGE: Record<InstanceState, StateBadgeState> = {
  running: "done",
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
const opLive = (op: { status: string } | null) => op !== null && (op.status === "queued" || op.status === "running");

type When = (v: string) => string;

/**
 * **A project's instances** (onboarding slices 5a, 5b): each issue worktree's instance of the project's `./stack`, its
 * N from the issue key (the plugin's `instance.sh`), and what `./stack status` said when it was last read. Staff can
 * ask for a read now, and start, stop, tear down or wipe an instance (Dagster runs the stack; a teardown or a wipe, which
 * also removes the worktree, its branch and the instance home, is confirmed first).
 * While a read or an op is going, the tab asks again. An issue an assigner run created links to its review screen, and
 * says (when its row is open) whether it is approved: information only, nothing here waits for it (JSW-17). Once its
 * reviewer approves, staff merge it through the project's landing queue, and the rows its landing left behind say so
 * (JSW-21, `MergePanel`).
 */
export default function InstancesTab({ slug }: { slug: string }) {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const loaded = useLoad(() => getInstances(slug), `instances:${slug}`);
  // A newer answer than the first load (a read or an op asked for, a poll), kept only for this project.
  const [latest, setLatest] = useState<{ slug: string; data: Instances } | null>(null);
  const data = latest?.slug === slug ? latest.data : (loaded.data ?? null);
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const refreshing = data?.refreshing ?? false;
  const live =
    refreshing ||
    (data?.instances.some((i) => opLive(i.last_op) || opLive(i.last_run) || opLive(i.last_review) || landingLive(i.last_landing)) ?? false);

  const reload = () => getInstances(slug).then((next) => setLatest({ slug, data: next }), () => undefined);

  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => void reload(), INSTANCES_POLL_MS);
    return () => clearInterval(timer);
    // `reload` is a fresh closure each render; the poll restarts only when liveness or the project changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live, slug]);

  const refresh = async () => {
    setBusy(true);
    setRefused(null);
    try {
      setLatest({ slug, data: await refreshInstances(slug) });
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setBusy(false);
    }
  };

  if (loaded.error !== undefined && data === null) return <InlineAlert severity="error" testId="instances-error">{t("instances.error")}</InlineAlert>;
  if (data === null) return <LoadingLine testId="instances-loading">{t("instances.loading")}</LoadingLine>;

  const when: When = (v) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));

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
      {data.resource_clashes.length > 0 && (
        <InlineAlert severity="warning" title={t("instances.resourceClash")} testId="instances-resource-clash">
          <Stack component="span" sx={{ gap: 0.5 }}>
            {data.resource_clashes.map((r) => (
              <span key={r.name} dir="ltr">{`${r.name}: ${r.detail}`}</span>
            ))}
            <span>
              <RouterLink to="/resources">{t("instances.resourceClashLink")}</RouterLink>
            </span>
          </Stack>
        </InlineAlert>
      )}
      {!data.has_stack && (
        <InlineAlert severity="info" testId="instances-no-stack">{t("instances.noProjectStack")}</InlineAlert>
      )}
      <Box sx={{ my: 2 }}>
        <AssignerPanel key={data.assigner?.id ?? "none"} slug={slug} initial={data.assigner} staff={staff} onChanged={() => void reload()} />
      </Box>
      {data.instances.length === 0 ? (
        <Typography sx={{ color: "text.secondary", mt: 1 }} data-testid="instances-empty">{t("instances.empty")}</Typography>
      ) : (
        <Stack sx={{ gap: 1, mt: 1 }}>
          {data.instances.map((instance) => (
            <InstanceRow
              key={instance.id}
              slug={slug}
              instance={instance}
              staff={staff}
              reviewable={instance.issue_key !== "" && data.reviewable.includes(instance.issue_key)}
              when={when}
              onChanged={() => void reload()}
            />
          ))}
        </Stack>
      )}
    </Box>
  );
}

type RowProps = { slug: string; instance: Instance; staff: boolean; reviewable: boolean; when: When; onChanged: () => void };

function InstanceRow({ slug, instance, staff, reviewable, when, onChanged }: RowProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState<InstanceAction | null>(null);
  const [confirming, setConfirming] = useState<InstanceAction | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const testId = `instance-${instance.issue_key || instance.id}`;
  const urls = Object.entries(instance.urls);
  const op = instance.last_op;
  const running = opLive(op);

  const ask = async (action: InstanceAction) => {
    setAsking(action);
    setRefused(null);
    try {
      await requestInstanceOp(slug, instance.id, action);
      onChanged();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setAsking(null);
      setConfirming(null);
    }
  };

  return (
    <ExpandableRow
      badge={instance.n ?? "?"}
      title={<span dir="ltr">{instance.issue_key || instance.worktree_path}</span>}
      meta={
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
          <StateBadge state={STATE_BADGE[instance.state]} label={t(`instances.state.${instance.state}`)} size="small" testId={`${testId}-state`} />
          {running && op !== null && (
            <StateBadge state={op.status === "queued" ? "waiting" : "running"} label={t(`instances.op.live.${op.action}`)} size="small" testId={`${testId}-op-live`} />
          )}
          {instance.last_run !== null && opLive(instance.last_run) && (
            <StateBadge
              state={instance.last_run.waiting > 0 ? "waiting" : "running"}
              label={instance.last_run.waiting > 0 ? t("setup.runs.waitingForYou") : t(`instances.run.live.${instance.last_run.status}`)}
              size="small"
              testId={`${testId}-run-live`}
            />
          )}
          {instance.last_review !== null && opLive(instance.last_review) && (
            <StateBadge
              state={instance.last_review.waiting > 0 ? "waiting" : "running"}
              label={instance.last_review.waiting > 0 ? t("setup.runs.waitingForYou") : t(`instances.review.live.${instance.last_review.status}`)}
              size="small"
              testId={`${testId}-review-live`}
            />
          )}
          {landingLive(instance.last_landing) && (
            <StateBadge
              state={instance.last_landing?.status === "queued" ? "waiting" : "running"}
              label={t(`instances.landing.state.${instance.last_landing?.status ?? "queued"}`)}
              size="small"
              testId={`${testId}-landing-live`}
            />
          )}
          {instance.behind.length > 0 && (
            <StateBadge state="waiting" label={t("instances.landing.behindTitle")} size="small" testId={`${testId}-behind-badge`} />
          )}
          {instance.conflicts.map((c) => (
            <StateBadge key={c.kind} state="waiting" label={t(`instances.conflict.${c.kind}`)} size="small" testId={`${testId}-conflict-${c.kind}`} />
          ))}
        </Stack>
      }
      preview={<span dir="ltr">{instance.branch || instance.worktree_path}</span>}
      tone={instance.conflicts.length > 0 ? "warning" : STATE_TONE[instance.state]}
      expanded={open}
      onChange={setOpen}
      testId={testId}
    >
      <Stack sx={{ gap: 1.5 }}>
        <Typography variant="body2" data-testid={`${testId}-explain`}>{t(`instances.explain.${instance.state}`, { n: instance.n })}</Typography>
        {reviewable && open && <IssueReviewLine slug={slug} issueKey={instance.issue_key} when={when} testId={`${testId}-issue-review`} />}
        {staff && (
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap", alignItems: "center" }} data-testid={`${testId}-actions`}>
            {ACTIONS.map((action) => {
              const why = instance.refusals[action];
              return (
                <Box component="span" key={action} title={why || undefined}>
                  <Button
                    variant={action === "start" ? "contained" : "outlined"}
                    color={DESTRUCTIVE.has(action) ? "error" : "primary"}
                    startIcon={ACTION_ICON[action]}
                    disabled={why !== "" || running || asking !== null}
                    onClick={() => (DESTRUCTIVE.has(action) ? setConfirming(action) : void ask(action))}
                    data-testid={`${testId}-${action}`}
                  >
                    {t(`instances.op.do.${action}`)}
                  </Button>
                </Box>
              );
            })}
          </Stack>
        )}
        {refused !== null && (
          <InlineAlert severity="error" title={t("instances.op.refused")} testId={`${testId}-op-refused`}>
            <span dir="auto">{refused}</span>
          </InlineAlert>
        )}
        {op !== null && <LastOp key={op.id} slug={slug} instance={instance} op={op} when={when} testId={`${testId}-op`} />}
        {instance.conflicts.map((c) => (
          <InlineAlert key={c.kind} severity="warning" testId={`${testId}-conflict-${c.kind}-detail`}>
            <span dir="auto">{conflictText(t, instance, c)}</span>
          </InlineAlert>
        ))}
        <KeyValueList
          rows={[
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
            { id: "worktree", label: t("instances.fields.worktree"), value: instance.worktree_path, dir: "ltr" },
            { id: "branch", label: t("instances.fields.branch"), value: instance.branch || "—", dir: "ltr" },
            { id: "home", label: t("instances.fields.home"), value: instance.home || "—", dir: "ltr" },
            { id: "owner", label: t("instances.fields.owner"), value: instance.owner || t("instances.noOwner"), dir: "ltr" },
            { id: "checked", label: t("instances.fields.checked"), value: when(instance.checked_at), dir: "ltr" },
          ]}
          testId={`${testId}-facts`}
        />
        {open && <ExecutorRunPanel slug={slug} instance={instance} staff={staff} onChanged={onChanged} testId={`${testId}-run`} />}
        {open && <ReviewerRunPanel slug={slug} instance={instance} staff={staff} onChanged={onChanged} testId={`${testId}-review`} />}
        <MergePanel slug={slug} instance={instance} staff={staff} open={open} when={when} onChanged={onChanged} testId={`${testId}-merge`} />
        {instance.status_text !== "" && (
          <Box>
            <Typography variant="subtitle2" component="h4">
              {instance.status_exit === null ? t("instances.reportNoExit") : t("instances.report", { code: instance.status_exit })}
            </Typography>
            <MachineText testId={`${testId}-report`}>{instance.status_text}</MachineText>
          </Box>
        )}
      </Stack>
      <ConfirmDialog
        open={confirming === "teardown"}
        onClose={() => setConfirming(null)}
        onConfirm={() => void ask("teardown")}
        title={t("instances.op.confirmTitle", { n: instance.n, key: instance.issue_key })}
        message={t("instances.op.confirmMessage", { n: instance.n })}
        confirmLabel={t("instances.op.do.teardown")}
        cancelLabel={t("instances.op.cancel")}
        tone="destructive"
        busy={asking === "teardown"}
        testId={`${testId}-confirm`}
      />
      <ConfirmDialog
        open={confirming === "wipe"}
        onClose={() => setConfirming(null)}
        onConfirm={() => void ask("wipe")}
        title={t("instances.op.wipeTitle", { n: instance.n ?? "?", key: instance.issue_key || instance.worktree_path })}
        message={t("instances.op.wipeMessage")}
        confirmLabel={t("instances.op.do.wipe")}
        cancelLabel={t("instances.op.cancel")}
        tone="destructive"
        busy={asking === "wipe"}
        testId={`${testId}-wipe-confirm`}
      >
        <Box component="ul" sx={{ my: 1, paddingInlineStart: 3 }} data-testid={`${testId}-wipe-list`}>
          {instance.n !== null && <li><span dir="ltr">{`./stack teardown --instance ${instance.n}`}</span>{t("instances.op.wipeTeardown")}</li>}
          <li>{t("instances.op.wipeWorktree")} <span dir="ltr">{instance.worktree_path}</span></li>
          {instance.branch !== "" && <li>{t("instances.op.wipeBranch")} <span dir="ltr">{instance.branch}</span></li>}
          {instance.home !== "" && <li>{t("instances.op.wipeHome")} <span dir="ltr">{instance.home}</span></li>}
        </Box>
        {instance.issue !== null && !instance.issue.done && (
          <InlineAlert severity="warning" testId={`${testId}-wipe-not-done`}>
            {instance.issue.status === ""
              ? t("instances.op.wipeNotSeen", { key: instance.issue_key })
              : t("instances.op.wipeNotDone", { key: instance.issue_key, status: instance.issue.status })}
          </InlineAlert>
        )}
      </ConfirmDialog>
    </ExpandableRow>
  );
}

/** The issue's review screen, and whether it is approved (read from Jira when the row opens). */
function IssueReviewLine({ slug, issueKey, when, testId }: { slug: string; issueKey: string; when: When; testId: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getIssueReview(slug, issueKey), `issue-review:${slug}:${issueKey}`);
  const approval = loaded.data?.approval;
  const state = loaded.loading
    ? t("issueReview.row.loading")
    : loaded.data === undefined
      ? t("issueReview.row.error")
      : approval
        ? t("issueReview.row.approved", { by: approval.by, when: Number.isNaN(Date.parse(approval.at)) ? approval.at : when(approval.at) })
        : t("issueReview.row.notApproved");
  return (
    <Stack direction="row" sx={{ gap: 1.5, flexWrap: "wrap", alignItems: "baseline" }} data-testid={testId}>
      <RouterLink to={`/projects/${slug}/issues/${issueKey}`} data-testid={`${testId}-link`}>{t("issueReview.row.link")}</RouterLink>
      <Typography variant="body2" component="span" sx={{ color: "text.secondary" }} data-testid={`${testId}-state`}>
        <span dir="auto">{state}</span>
      </Typography>
    </Stack>
  );
}

/** The instance's latest op: what was asked, how it went, and its log on request. */
function LastOp({ slug, instance, op, when, testId }: { slug: string; instance: Instance; op: InstanceOp; when: When; testId: string }) {
  const { t } = useTranslation();
  const [log, setLog] = useState<InstanceOpLog | null>(null);
  const [logFailed, setLogFailed] = useState(false);
  const live = opLive(op);
  const action = t(`instances.op.name.${op.action}`);
  const line = live
    ? t(`instances.op.status.${op.status}`, { action, by: op.requested_by })
    : t(`instances.op.status.${op.status}`, { action, when: when(op.finished ?? op.created) });
  const showLog = async () => {
    setLogFailed(false);
    try {
      setLog(await getInstanceOpLog(slug, instance.id, op.id));
    } catch {
      setLogFailed(true);
    }
  };
  return (
    <Box data-testid={testId}>
      {op.status === "failed" ? (
        <InlineAlert severity="error" title={line} testId={`${testId}-failed`}>
          <span dir="auto">{op.error}</span>
        </InlineAlert>
      ) : (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-line`}>{line}</Typography>
      )}
      {op.has_log && !live && (
        <Button size="small" sx={{ mt: 0.5 }} onClick={() => void showLog()} data-testid={`${testId}-show-log`}>
          {log === null ? t("instances.op.showLog") : t("instances.op.reloadLog")}
        </Button>
      )}
      {logFailed && <InlineAlert severity="error" testId={`${testId}-log-error`}>{t("instances.op.logError")}</InlineAlert>}
      {log !== null && (
        <Box sx={{ mt: 0.5 }}>
          {log.truncated && <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("instances.op.logTruncated")}</Typography>}
          <MachineText testId={`${testId}-log`}>{log.error ?? (log.text || t("instances.op.logEmpty"))}</MachineText>
        </Box>
      )}
    </Box>
  );
}

function MachineText({ children, testId }: { children: string; testId: string }) {
  return (
    <Box
      component="pre"
      dir="ltr"
      data-testid={testId}
      sx={{ m: 0, mt: 0.5, fontFamily: "monospace", fontSize: "caption.fontSize", whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: 360, overflowY: "auto" }}
    >
      {children}
    </Box>
  );
}

function conflictText(t: ReturnType<typeof useTranslation>["t"], instance: Instance, c: InstanceConflict) {
  if (c.kind === "shares_n") return t("instances.conflictDetail.shares_n", { n: instance.n, others: c.with.join(", ") });
  return t("instances.conflictDetail.held", { n: instance.n, owner: c.with });
}
