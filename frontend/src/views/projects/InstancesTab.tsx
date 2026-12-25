import { useState } from "react";
import { Link as RouterLink } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import RefreshRoundedIcon from "@mui/icons-material/RefreshRounded";

import { refusalText } from "../../api/client";
import { getIssueReview } from "../../api/review";
import type { SetupRun } from "../../api/setup";
import type { Instance, Instances, KeptInstanceSummary } from "../../api/types";
import { getInstance, getInstances, refreshInstances } from "../../api/workspace";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { ExpandableRow } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { useIsStaff } from "../auth/AuthProvider";
import { jobPath } from "../jobs/jobFormat";
import AssignerPanel from "./AssignerPanel";
import ExecutorRunPanel from "./ExecutorRunPanel";
import InstanceStack from "./InstanceStack";
import { INSTANCE_FAMILIES, isKept, landedStop, opLive, STATE_BADGE, STATE_TONE, type When } from "./instanceState";
import KeptInstance from "./KeptInstance";
import MergePanel, { LandingLine } from "./MergePanel";
import NewPlaygroundDialog from "./NewPlaygroundDialog";
import PlaygroundAge from "./PlaygroundAge";
import { playgroundPath } from "./playgroundFormat";
import { MergeConflictBadges } from "../shared/MergeConflicts";
import { LANDING_BADGE, landingLive, landingPending } from "./landingState";
import QaRunPanel from "./QaRunPanel";
import ReviewerRunPanel from "./ReviewerRunPanel";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { useLoad } from "../shared/useLoad";
import { ofFamilies, useEventRefresh } from "../shared/useEventRefresh";

/**
 * **A project's instances** (onboarding slices 5a, 5b): each issue worktree's instance of the project's `./stack`, its
 * N the worktree's own (the first line of `./stack status --instance auto`, stack contract 3: none yet, "no instance
 * yet", until a start or the executor has ./stack take one: JSW-31, JSW-133), and what `./stack status` said when it
 * was last read. Staff can
 * ask for a read now, and start, stop, tear down or wipe an instance (Dagster runs the stack; a teardown or a wipe, which
 * also removes the worktree, its branch and the instance home, is confirmed first).
 * It reads again when one of the project's events names its rows (the event stream); while a read or an op is going
 * and the stream is down, it asks again. An issue an assigner run created links to its review screen, and
 * says (when its row is open) whether it is approved: information only, nothing here waits for it (JSW-17). Once its
 * reviewer approves, staff merge it through the project's landing queue, and the rows its landing left behind say so
 * (JSW-21, `MergePanel`). A wiped or gone instance is kept (JSW-26): those rows (the list's `kept`, their own fields
 * only) are folded under "Wiped (n)" after the live ones, newest first; an opened one reads its record (`getInstance`),
 * read only (`KeptInstance`).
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
  const [newOpen, setNewOpen] = useState(false);
  const refreshing = data?.refreshing ?? false;
  const live =
    refreshing ||
    (data?.instances.some((i) => opLive(i.last_op) || opLive(i.last_run) || opLive(i.last_qa ?? null) || opLive(i.last_review) || landingLive(i.last_landing)) ?? false);

  const reload = () => getInstances(slug).then((next) => setLatest({ slug, data: next }), () => undefined);

  // The project's events say when to read again (JSW-42); while the stream is down and something is going, a poll.
  useEventRefresh(ofFamilies(INSTANCE_FAMILIES, slug), () => void reload(), { active: live, fallbackMs: LIVE_POLL_MS });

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
  const liveRows = data.instances.filter((i) => !isKept(i));
  // Kept rows come apart, light (JSW-26): the poll's cost doesn't grow with them; a row's record is read when opened.
  const keptRows = [...data.kept].sort((a, b) => (b.retired_at ?? "").localeCompare(a.retired_at ?? "") || b.id - a.id);

  return (
    <Box component="section" aria-labelledby="instances-title" data-testid="instances">
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 1 }}>
        <Typography variant="h6" component="h2" id="instances-title">{t("instances.title")}</Typography>
        {refreshing && <StateBadge state="running" label={t("instances.refreshing")} testId="instances-refreshing" />}
        <Box sx={{ flexGrow: 1 }} />
        {staff && (
          <Button variant="outlined" startIcon={<AddRoundedIcon />} onClick={() => setNewOpen(true)} data-testid="instances-new-playground">
            {t("playgrounds.new")}
          </Button>
        )}
        {staff && (
          <Button variant="outlined" startIcon={<RefreshRoundedIcon />} onClick={() => void refresh()} disabled={busy || refreshing} data-testid="instances-refresh">
            {t("instances.refresh")}
          </Button>
        )}
      </Stack>
      {newOpen && <NewPlaygroundDialog open onClose={() => setNewOpen(false)} slug={slug} testId="instances-new-playground-dialog" />}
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
      {liveRows.length === 0 ? (
        <Typography sx={{ color: "text.secondary", mt: 1 }} data-testid="instances-empty">{t("instances.empty")}</Typography>
      ) : (
        <Stack sx={{ gap: 1, mt: 1 }}>
          {liveRows.map((instance) => (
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
      {keptRows.length > 0 && <KeptSection slug={slug} rows={keptRows} staff={staff} when={when} />}
    </Box>
  );
}

/** The wiped and gone instances, folded after the live ones (JSW-26), newest first. */
function KeptSection({ slug, rows, staff, when }: { slug: string; rows: KeptInstanceSummary[]; staff: boolean; when: When }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <Box sx={{ mt: 2 }}>
      <ExpandableRow
        title={t("instances.kept.section", { n: rows.length })}
        preview={t("instances.kept.sectionPreview")}
        expanded={open}
        onChange={setOpen}
        testId="instances-kept"
      >
        {open ? (
          <Stack sx={{ gap: 1 }}>
            {rows.map((instance) => <KeptRow key={instance.id} slug={slug} instance={instance} staff={staff} when={when} />)}
          </Stack>
        ) : null}
      </ExpandableRow>
    </Box>
  );
}

function KeptRow({ slug, instance, staff, when }: { slug: string; instance: KeptInstanceSummary; staff: boolean; when: When }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const testId = `kept-${instance.id}`;
  const left = instance.left?.length ?? 0;
  return (
    <ExpandableRow
      badge={instance.n ?? "?"}
      title={<span dir="ltr">{instance.issue_key || instance.worktree_path}</span>}
      meta={<StateBadge state={STATE_BADGE[instance.state]} label={t(`instances.state.${instance.state}`)} size="small" testId={`${testId}-state`} />}
      preview={
        <>
          {instance.retired_at !== null && <>{when(instance.retired_at)} · </>}
          <span dir="ltr">{instance.branch || instance.worktree_path}</span>
          {left > 0 && <> · {t("instances.kept.leftCount", { n: left })}</>}
        </>
      }
      tone={STATE_TONE[instance.state]}
      expanded={open}
      onChange={setOpen}
      headingLevel={4}
      testId={testId}
    >
      {open ? <KeptRecord slug={slug} id={instance.id} staff={staff} when={when} testId={testId} /> : null}
    </ExpandableRow>
  );
}

/** An opened kept row's record, read for that one instance (JSW-26): its ops, its runs and its landing. */
function KeptRecord({ slug, id, staff, when, testId }: { slug: string; id: number; staff: boolean; when: When; testId: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getInstance(slug, id), `instance:${slug}:${id}`);
  if (loaded.error !== undefined) return <InlineAlert severity="error" testId={`${testId}-record-error`}>{t("instances.kept.error")}</InlineAlert>;
  const instance = loaded.data;
  if (instance === undefined) return <LoadingLine testId={`${testId}-record-loading`}>{t("instances.kept.loading")}</LoadingLine>;
  return (
    <KeptInstance slug={slug} instance={instance} when={when} issueLink testId={`${testId}-record`}>
      {/* Its runs and its landing, the same panels as a live row's, read only: nothing runs in a worktree that is gone. */}
      <ExecutorRunPanel key={runKey(instance.last_run)} slug={slug} issueKey={instance.issue_key} instance={instance} latest={instance.last_run} staff={staff} readOnly onChanged={() => undefined} testId={`${testId}-run`} />
      <QaRunPanel key={runKey(instance.last_qa ?? null)} slug={slug} issueKey={instance.issue_key} instance={instance} latest={instance.last_qa ?? null} staff={staff} readOnly onChanged={() => undefined} testId={`${testId}-qa`} />
      <ReviewerRunPanel key={runKey(instance.last_review)} slug={slug} issueKey={instance.issue_key} instance={instance} latest={instance.last_review} staff={staff} readOnly onChanged={() => undefined} testId={`${testId}-review`} />
      {instance.last_landing !== null && (
        <Box data-testid={`${testId}-landing`}>
          <Typography variant="subtitle2" component="h4">{t("instances.kept.landing")}</Typography>
          <LandingLine landing={instance.last_landing} when={when} testId={`${testId}-landing-line`} />
        </Box>
      )}
    </KeptInstance>
  );
}

/** A run panel's key: the run it shows. A row's run that changes (a run started from the issue's view, by `jsw` or by a
 * landing) remounts the panel on the new one, its transcript, cards and Stop (JSW-67), as the issue view's panels do. */
const runKey = (run: SetupRun | null) => run?.id ?? "none";

type RowProps = { slug: string; instance: Instance; staff: boolean; reviewable: boolean; when: When; onChanged: () => void };

function InstanceRow({ slug, instance, staff, reviewable, when, onChanged }: RowProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const playground = instance.kind === "playground" ? (instance.playground ?? null) : null;
  const testId = playground !== null ? `playground-${playground.name}` : `instance-${instance.issue_key || instance.id}`;
  const op = instance.last_op;
  const running = opLive(op);
  const qa = instance.last_qa ?? null;
  const landed = landedStop(op);

  return (
    <ExpandableRow
      badge={instance.n ?? "?"}
      title={<span dir="ltr">{playground?.name ?? (instance.issue_key || instance.worktree_path)}</span>}
      meta={
        <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
          <StateBadge state={STATE_BADGE[instance.state]} label={t(`instances.state.${instance.state}`)} size="small" testId={`${testId}-state`} />
          {running && op !== null && (
            <StateBadge state={op.status === "queued" ? "waiting" : "running"} label={t(`instances.op.live.${op.action}`)} size="small" testId={`${testId}-op-live`} />
          )}
          {landed?.status === "failed" && instance.state !== "absent" && (
            <StateBadge state="failed" label={t("instances.op.landed.failedBadge")} size="small" testId={`${testId}-landed-failed`} />
          )}
          {instance.last_run !== null && opLive(instance.last_run) && (
            <StateBadge
              state={instance.last_run.waiting > 0 ? "waiting" : "running"}
              label={instance.last_run.waiting > 0 ? t("setup.runs.waitingForYou") : t(`instances.run.live.${instance.last_run.status}`)}
              size="small"
              testId={`${testId}-run-live`}
            />
          )}
          {qa !== null && opLive(qa) && (
            <StateBadge
              state={qa.waiting > 0 ? "waiting" : "running"}
              label={qa.waiting > 0 ? t("setup.runs.waitingForYou") : t(`instances.qa.live.${qa.status}`)}
              size="small"
              testId={`${testId}-qa-live`}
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
          {landingPending(instance.last_landing) && (
            <StateBadge
              state={LANDING_BADGE[instance.last_landing?.status ?? "queued"]}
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
          <MergeConflictBadges merge={instance.merge ?? null} testId={`${testId}-conflict-merge`} />
        </Stack>
      }
      preview={
        <>
          {playground !== null && <><PlaygroundAge created={instance.created} testId={`${testId}-age`} /> · </>}
          {instance.n === null && instance.state === "absent" && <>{playground !== null && !playground.made ? t("playgrounds.notMade") : t("instances.noInstance")} · </>}
          {landed?.status === "done" && instance.state === "stopped" && <><span data-testid={`${testId}-landed`}>{t("instances.op.landed.short")}</span> · </>}
          <span dir="ltr">{instance.branch || instance.worktree_path}</span>
        </>
      }
      tone={instance.conflicts.length > 0 ? "warning" : STATE_TONE[instance.state]}
      expanded={open}
      onChange={setOpen}
      testId={testId}
    >
      <InstanceStack
        slug={slug}
        instance={instance}
        staff={staff}
        when={when}
        onChanged={onChanged}
        afterExplain={reviewable && open && <IssueReviewLine slug={slug} issueKey={instance.issue_key} when={when} testId={`${testId}-issue-review`} />}
        beforeReport={playground !== null ? (
          // JSW-122: a playground has no issue yet: no skill runs in it and nothing lands; its page has its changes.
          <Stack sx={{ gap: 0.5 }} data-testid={`${testId}-playground`}>
            <Typography variant="body2">{t("playgrounds.row")}</Typography>
            <Box component={RouterLink} to={playgroundPath(slug, instance.id)} sx={{ color: "primary.main" }} data-testid={`${testId}-link`}>
              {t("playgrounds.open")}
            </Box>
          </Stack>
        ) : instance.kind === "job" ? (
          // JSW-101: a job's environment runs no issue's skill and lands nothing: its job's page is where it is used.
          <Typography variant="body2" data-testid={`${testId}-job`}>
            {instance.job ? (
              <Box component={RouterLink} to={jobPath(slug, instance.job.id)} sx={{ color: "primary.main" }}>
                <span dir="auto">{t("instances.jobRow", { title: instance.job.title || `#${instance.job.id}` })}</span>
              </Box>
            ) : t("instances.jobRow", { title: "—" })}
          </Typography>
        ) : (
          <>
            {open && (
              <ExecutorRunPanel key={runKey(instance.last_run)} slug={slug} issueKey={instance.issue_key} instance={instance} latest={instance.last_run} staff={staff} onChanged={onChanged} testId={`${testId}-run`} />
            )}
            {open && (
              <QaRunPanel key={runKey(qa)} slug={slug} issueKey={instance.issue_key} instance={instance} latest={qa} staff={staff} onChanged={onChanged} testId={`${testId}-qa`} />
            )}
            {open && (
              <ReviewerRunPanel key={runKey(instance.last_review)} slug={slug} issueKey={instance.issue_key} instance={instance} latest={instance.last_review} staff={staff} onChanged={onChanged} testId={`${testId}-review`} />
            )}
            <MergePanel
              slug={slug}
              issueKey={instance.issue_key}
              instance={instance}
              landing={instance.last_landing}
              review={instance.last_review}
              lastRun={instance.last_run}
              staff={staff}
              open={open}
              when={when}
              onChanged={onChanged}
              testId={`${testId}-merge`}
            />
          </>
        )}
        testId={testId}
      />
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
