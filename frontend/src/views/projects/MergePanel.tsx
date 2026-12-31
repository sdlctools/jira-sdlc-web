import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import CallMergeRoundedIcon from "@mui/icons-material/CallMergeRounded";
import SyncRoundedIcon from "@mui/icons-material/SyncRounded";

import { refusalText } from "../../api/client";
import { requestExecutorRun, type SetupRun } from "../../api/setup";
import type { Instance, Landing, LandingStep, MergeCheck, MergeCheckPr } from "../../api/types";
import { cancelLanding, getMergeCheck, requestLanding } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { LoadingLine } from "../../design-system/components/states";
import InstanceCopyHint from "../shared/InstanceCopyHint";
import { MergeConflictCard } from "../shared/MergeConflicts";
import SignInHint from "../shared/SignInHint";
import { useLoad } from "../shared/useLoad";
import { LANDING_BADGE, landingPending, REFRESH_NOTE } from "./landingState";

type Props = {
  slug: string;
  issueKey: string;
  /** The issue's instance: a merge and its check run from its worktree. `null` = none (never planned with one, or wiped). */
  instance: Instance | null;
  /** The issue's latest landing, its latest reviewer run and its latest executor run: the instance's (the Instances
   * tab), or the issue's by key (the issue view, JSW-23). */
  landing: Landing | null;
  review: SetupRun | null;
  lastRun: SetupRun | null;
  /** Why Merge isn't offered without an instance, said under the panel. */
  noInstance?: string;
  staff: boolean;
  open: boolean;
  when: (v: string) => string;
  onChanged: () => void;
  testId: string;
};

/**
 * **Merge, through the project's landing queue** (JSW-21). Once the issue's latest reviewer run is approved, staff merge
 * it from here: a landing merges its PR(s) (and, with member repos, the reviewer's landing PR), one landing at a time
 * per project, in the order they were asked for. Before that the row shows what the merge will check: the
 * verdict, each PR's checks, sensitive paths, and its size (information only). A worktree whose branch doesn't contain
 * what landed since says it is behind, with a refresh by an executor run. A merge conflict with its base pauses the issue
 * (JSW-32: the plugin's story machine, `repos.sh next`, reads `conflict`): the card above it says so and asks how to resolve it (JSW-33), and Merge
 * is refused with its reason. A landing that met the pause waits, paused, and carries on as a new landing once the
 * resolution review approves.
 */
export default function MergePanel({ slug, issueKey, instance, landing, review, lastRun, noInstance = "", staff, open, when, onChanged, testId }: Props) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const [asking, setAsking] = useState<"merge" | "cancel" | "refresh" | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  // A paused landing (JSW-33) is pending as a live one is: no check, no Merge, but a cancel.
  const live = landingPending(landing);
  const approved = review?.outcome === "approved";
  // Behind its base is noise once the issue is merged: its landing done, or repos.sh next read merged (JSW-27).
  const behind = landing?.status === "done" || instance?.machine?.merged === true ? [] : instance?.behind ?? [];
  const refusal = instance === null ? noInstance : instance.landing_refusal;
  // An instance's app acts only on its own worktree (JSW-29): another's Merge, cancel and refresh show disabled.
  const copyReason = instance?.read_only ?? "";
  const acts = staff && copyReason === "";
  // The check reads GitHub: only for an approved issue whose row is open, and again once its review or landing changes.
  const checkKey = `merge-check:${slug}:${instance?.id ?? 0}:${review?.id ?? 0}:${landing?.id ?? 0}:${landing?.status ?? ""}`;
  // Merged outside the app (by hand on GitHub), as repos.sh next last read it since the latest run (JSW-25).
  const mergedByMachine = instance?.machine?.merged === true && !live && landing?.status !== "done";
  const showCheck = instance !== null && open && approved && !live && landing?.status !== "done" && !mergedByMachine;
  // What the row offers; without staff it shows disabled, the hint under it saying why (JSW-25).
  const offersCancel = landing !== null && (landing.status === "queued" || landing.status === "paused");
  const offersMerge = !offersCancel && approved && landing?.status !== "done" && !mergedByMachine;
  const offersRefresh = instance !== null && behind.length > 0;

  const act = async (what: "merge" | "cancel" | "refresh", call: () => Promise<unknown>) => {
    setAsking(what);
    setRefused(null);
    try {
      await call();
      onChanged();
    } catch (cause) {
      setRefused(refusalText(cause));
    } finally {
      setAsking(null);
      setConfirming(false);
    }
  };

  if (!issueKey) return null;
  return (
    <Box data-testid={testId}>
      <Typography variant="subtitle2" component="h4">{t("instances.landing.title")}</Typography>
      <Stack sx={{ gap: 1, mt: 0.5 }}>
        {instance !== null && instance.merge !== undefined && (
          <MergeConflictCard
            slug={slug}
            instanceId={instance.id}
            merge={instance.merge}
            acts={acts}
            when={when}
            onChanged={onChanged}
            testId={`${testId}-conflicts`}
          />
        )}
        {instance !== null && behind.length > 0 && (
          <InlineAlert severity="warning" title={t("instances.landing.behindTitle")} testId={`${testId}-behind`}>
            <Stack component="span" sx={{ gap: 0.5 }}>
              {behind.map((tip) => (
                <span key={tip.repo}>
                  {t(tip.repo === "." ? "instances.landing.behind" : "instances.landing.behindMember", { base: tip.base, key: tip.key, repo: tip.repo })}{" "}
                  <span dir="ltr">{tip.sha.slice(0, 7)}</span>
                </span>
              ))}
              <span>
                <Button
                  size="small"
                  startIcon={<SyncRoundedIcon />}
                  disabled={!acts || asking !== null || lastRun?.status === "queued" || lastRun?.status === "running"}
                  onClick={() => void act("refresh", () => requestExecutorRun(slug, instance.id, REFRESH_NOTE))}
                  data-testid={`${testId}-refresh`}
                >
                  {t("instances.landing.refresh")}
                </Button>
              </span>
            </Stack>
          </InlineAlert>
        )}
        {landing !== null && <LandingLine landing={landing} when={when} testId={`${testId}-landing`} />}
        {mergedByMachine && instance.machine !== null && (
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={`${testId}-merged-by-machine`}>
            <StateBadge state="done" label={t("instances.landing.mergedByMachine")} size="small" testId={`${testId}-merged-by-machine-badge`} />
            <Typography variant="body2" component="span">{t("instances.landing.mergedByMachineLine", { when: instance.machine.read_at !== null ? when(instance.machine.read_at) : "" })}</Typography>
            {instance.machine.reason !== "" && <Typography variant="body2" component="span" dir="ltr" sx={{ color: "text.secondary" }}>{instance.machine.reason}</Typography>}
          </Stack>
        )}
        {/* JSW-44: merged with no landing of the app's behind it, so nothing here checked that merge. */}
        {mergedByMachine && instance.machine?.outside_at != null && (
          <InlineAlert severity="warning" title={t("instances.landing.mergedOutside")} testId={`${testId}-merged-outside`}>
            {t("instances.landing.mergedOutsideLine", { when: when(instance.machine.outside_at) })}
          </InlineAlert>
        )}
        {showCheck && (
          <CheckView key={checkKey} slug={slug} instanceId={instance.id} cacheKey={checkKey} onMerged={onChanged} testId={`${testId}-check`} />
        )}
        {!approved && landing === null && !mergedByMachine && (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-not-approved`}>
            {t("instances.landing.notApproved")}
          </Typography>
        )}
        {instance === null && noInstance !== "" && (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-no-instance`}>{noInstance}</Typography>
        )}
        {(offersCancel || offersMerge) && (
          <Stack direction="row" sx={{ gap: 1, flexWrap: "wrap" }}>
            {offersCancel ? (
              <Button
                variant="outlined"
                disabled={!acts || asking !== null}
                onClick={() => void act("cancel", () => cancelLanding(slug, landing.id))}
                data-testid={`${testId}-cancel`}
              >
                {t("instances.landing.cancel")}
              </Button>
            ) : (
              offersMerge && (
                <Box component="span" title={refusal || undefined}>
                  <Button
                    variant="contained"
                    startIcon={<CallMergeRoundedIcon />}
                    disabled={!acts || instance === null || refusal !== "" || live || asking !== null}
                    onClick={() => setConfirming(true)}
                    data-testid={`${testId}-merge`}
                  >
                    {t("instances.landing.merge")}
                  </Button>
                </Box>
              )
            )}
          </Stack>
        )}
        {(offersCancel || offersMerge || offersRefresh) && <SignInHint text={t("auth.hint.merge")} testId={`${testId}-sign-in-hint`} />}
        {(offersCancel || offersMerge || offersRefresh) && <InstanceCopyHint reason={copyReason} testId={`${testId}-copy-hint`} />}
        {refused !== null && (
          <InlineAlert severity="error" title={t("instances.landing.refused")} testId={`${testId}-refused`}>
            <span dir="auto">{refused}</span>
          </InlineAlert>
        )}
      </Stack>
      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => instance !== null && void act("merge", () => requestLanding(slug, instance.id))}
        title={t("instances.landing.confirmTitle", { key: issueKey })}
        message={t("instances.landing.confirmMessage")}
        confirmLabel={t("instances.landing.merge")}
        cancelLabel={t("instances.op.cancel")}
        busy={asking === "merge"}
        testId={`${testId}-confirm`}
      />
    </Box>
  );
}

export function LandingLine({ landing, when, testId }: { landing: Landing; when: (v: string) => string; testId: string }) {
  const { t, i18n } = useTranslation();
  // When a pause between two tries ends (JSW-179), by the reader's clock. It stands after the detail, whose last words may be
  // "… merged": so it says that the time is the try's.
  const nextAt = (step: LandingStep | null) =>
    step?.next_at === undefined
      ? ""
      : ` ${t(step.begun === true ? "instances.landing.stepBegunAt" : "instances.landing.stepNextAt", { time: new Intl.DateTimeFormat(i18n.language, { timeStyle: "medium" }).format(new Date(step.next_at)) })}`;
  const last = landing.steps.length > 0 ? landing.steps[landing.steps.length - 1] : null;
  const line =
    landing.status === "queued"
      ? landing.after.length > 0
        ? t("instances.landing.status.queuedAfter", { keys: landing.after.join(", ") })
        : t("instances.landing.status.queuedNext")
      : landing.status === "running"
        ? `${t("instances.landing.status.running", { step: last?.detail ?? "" })}${nextAt(last)}`
        : landing.status === "paused"
          ? t("instances.landing.status.paused")
          : landing.status === "resumed" && landing.resumed_by !== null
            ? t("instances.landing.status.resumed", { id: landing.resumed_by })
            : t(`instances.landing.status.${landing.status === "resumed" ? "resumedUnknown" : landing.status}`, { when: when(landing.finished ?? landing.created), by: landing.requested_by });
  return (
    <Stack sx={{ gap: 0.5 }} data-testid={testId}>
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <StateBadge state={LANDING_BADGE[landing.status]} label={t(`instances.landing.state.${landing.status}`)} size="small" testId={`${testId}-badge`} />
        <Typography variant="body2" component="span" dir="auto" data-testid={`${testId}-line`}>{line}</Typography>
      </Stack>
      {landing.resumes !== null && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-resumes`}>
          {t("instances.landing.resumes", { id: landing.resumes })}
        </Typography>
      )}
      {landing.status === "failed" && (
        <InlineAlert severity="error" title={t("instances.landing.failed")} testId={`${testId}-error`}>
          <span dir="auto">{landing.error}</span>
        </InlineAlert>
      )}
      {landing.status === "paused" && landing.error !== "" && (
        <InlineAlert severity="warning" title={t("instances.landing.pausedTitle")} testId={`${testId}-error`}>
          <span dir="auto">{landing.error}</span>
        </InlineAlert>
      )}
      {landing.merged.length > 0 && (
        <Typography variant="body2" component="div" sx={{ color: "text.secondary" }} data-testid={`${testId}-merged`}>
          {t("instances.landing.merged")}{" "}
          {landing.merged.map((url, i) => (
            <span key={url}>
              {i > 0 && ", "}
              <a href={url} target="_blank" rel="noreferrer" dir="ltr">{url.replace(/^https:\/\/github\.com\//, "")}</a>
            </span>
          ))}
        </Typography>
      )}
      {landing.steps.length > 0 && (
        <Box component="ol" sx={{ m: 0, paddingInlineStart: 3, color: "text.secondary", typography: "caption" }} data-testid={`${testId}-steps`}>
          {landing.steps.map((step, i) => (
            <li key={i}>
              {t(`instances.landing.step.${step.step}`)}: <span dir="ltr">{step.detail}</span>
              {nextAt(step)}
              {!step.ok && ` (${t("instances.landing.stepFailed")})`}
            </li>
          ))}
        </Box>
      )}
    </Stack>
  );
}

type CheckViewProps = {
  slug: string;
  instanceId: number;
  cacheKey: string;
  /** The machine read merged (by hand on GitHub): the server kept it for the issue, so the screen reads it again. */
  onMerged: () => void;
  testId: string;
};

function CheckView({ slug, instanceId, cacheKey, onMerged, testId }: CheckViewProps) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getMergeCheck(slug, instanceId), cacheKey);
  const merged = loaded.data?.phase === "merged";
  useEffect(() => {
    if (merged) onMerged();
    // Once per check that reads merged; `onMerged` is a fresh closure each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [merged]);
  if (loaded.loading) return <LoadingLine testId={`${testId}-loading`}>{t("instances.landing.checking")}</LoadingLine>;
  if (loaded.data === undefined) return <InlineAlert severity="error" testId={`${testId}-load-error`}>{t("instances.landing.checkError")}</InlineAlert>;
  const check: MergeCheck = loaded.data;
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      {check.review !== null && check.review.outcome === "approved" && (
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }} data-testid={`${testId}-verdict`}>
          <StateBadge state="done" label={t("instances.review.verdict.approved")} size="small" testId={`${testId}-verdict-badge`} />
          <Typography variant="body2" component="span" dir="auto">{check.review.marker}</Typography>
        </Stack>
      )}
      {check.error !== "" ? (
        <InlineAlert severity="error" title={t("instances.landing.checkError")} testId={`${testId}-error`}>
          <span dir="auto">{check.error}</span>
        </InlineAlert>
      ) : (
        <Typography variant="caption" component="p" sx={{ color: "text.secondary" }} data-testid={`${testId}-phase`}>
          {t("instances.landing.phase")} <span dir="ltr">{`${check.phase}: ${check.reason}`}</span>
        </Typography>
      )}
      {check.prs.map((pr) => (
        <PrCheck key={`${pr.slug}#${pr.number}`} pr={pr} testId={`${testId}-pr-${pr.number}`} />
      ))}
    </Stack>
  );
}

function PrCheck({ pr, testId }: { pr: MergeCheckPr; testId: string }) {
  const { t, i18n } = useTranslation();
  const num = (v: number) => new Intl.NumberFormat(i18n.language).format(v);
  const counts = pr.checks.counts;
  const later = pr.after_land ?? [];
  // A red one that only the merge can turn green doesn't hold this merge back: said below, not among the failing ones.
  const red = pr.checks.failing.filter((c) => c.after_land !== true);
  const checksState: StateBadgeState =
    counts === null || red.length > 0 ? "failed" : counts.pending > 0 || later.length > 0 ? "waiting" : counts.pass > 0 ? "done" : "idle";
  const checksLabel =
    counts === null
      ? t("instances.landing.checksUnknown")
      : pr.checks.total === 0
        ? t("instances.landing.checksNone")
        : t("instances.landing.checksCounts", { pass: counts.pass, fail: counts.fail + counts.cancel, pending: counts.pending });
  return (
    <Stack sx={{ gap: 0.5 }} data-testid={testId}>
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <a href={pr.url} target="_blank" rel="noreferrer" dir="ltr">{`${pr.slug}#${pr.number}`}</a>
        <StateBadge state={checksState} label={checksLabel} size="small" testId={`${testId}-checks`} />
        {pr.additions != null && pr.deletions != null && pr.changed_files != null && (
          <Typography variant="body2" component="span" sx={{ color: "text.secondary" }} data-testid={`${testId}-size`}>
            <span dir="ltr">{`+${num(pr.additions)} −${num(pr.deletions)}`}</span>
            {" · "}
            {t("instances.landing.files", { count: pr.changed_files, n: num(pr.changed_files) })}
          </Typography>
        )}
      </Stack>
      {pr.checks.error !== "" && <InlineAlert severity="warning" testId={`${testId}-checks-error`}><span dir="auto">{pr.checks.error}</span></InlineAlert>}
      {later.length > 0 && (
        <InlineAlert severity="info" title={t("instances.landing.afterLand")} testId={`${testId}-after-land`}>
          <span dir="ltr">{later.join(", ")}</span>
          {" · "}
          {t("instances.landing.afterLandWhy")}
        </InlineAlert>
      )}
      {red.length > 0 && (
        <InlineAlert severity="error" title={t("instances.landing.redChecks")} testId={`${testId}-red`}>
          <span dir="ltr">{red.map((c) => (c.workflow ? `${c.workflow} / ${c.name}` : c.name)).join(", ")}</span>
        </InlineAlert>
      )}
      {pr.error !== "" && <InlineAlert severity="warning" testId={`${testId}-error`}><span dir="auto">{pr.error}</span></InlineAlert>}
      {(pr.sensitive?.length ?? 0) > 0 && (
        <InlineAlert severity="warning" title={t("instances.landing.sensitive")} testId={`${testId}-sensitive`}>
          <span dir="ltr">{pr.sensitive?.join(", ")}</span>
        </InlineAlert>
      )}
      {pr.error === "" && pr.files_complete === false && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-partial`}>
          {t("instances.landing.filesPartial", { listed: pr.files_listed ?? 0, total: pr.changed_files ?? 0 })}
        </Typography>
      )}
      {pr.mergeable === "CONFLICTING" && (
        <InlineAlert severity="warning" testId={`${testId}-conflicting`}>{t("instances.landing.conflicting")}</InlineAlert>
      )}
    </Stack>
  );
}
