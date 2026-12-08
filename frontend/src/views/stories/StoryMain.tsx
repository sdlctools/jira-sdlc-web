import { useState } from "react";
import { Link as RouterLink, useParams } from "react-router";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import CloseRoundedIcon from "@mui/icons-material/CloseRounded";

import { ApiError, refusalText } from "../../api/client";
import { isActivity } from "../../api/events";
import { setGrant } from "../../api/grants";
import {
  editStoryEdge, getStory, landStory, readStory, START_SCOPE, startFeature, storyCommand,
  type FeatureState, type Story, type StoryAction, type StoryFeature,
} from "../../api/stories";
import { IssueStatusChip } from "../../blocks/status";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { RadioGroupField, SelectField, TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { IconAction } from "../../design-system/components/toolbars";
import { MarkdownText } from "../../design-system/patterns/content";
import { DagGraph, type DagNode } from "../../design-system/patterns/graphs";
import { useIsStaff } from "../auth/AuthProvider";
import { usePageTitle } from "../main/pageTitle";
import { LandingLine } from "../projects/MergePanel";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import ScreenHeader from "../shared/ScreenHeader";
import SignInHint from "../shared/SignInHint";
import { useEventRefresh } from "../shared/useEventRefresh";
import { useLoad } from "../shared/useLoad";

/** Each feature state's bar, a palette key (`DagGraph`'s tone). */
const FEATURE_TONE: Record<FeatureState, string> = {
  merged: "success.main", approved: "success.light", merging: "success.light", landing: "success.light",
  "in-review": "secondary.main", "in-progress": "info.main", ready: "warning.main", blocked: "text.disabled",
  conflict: "error.main", stopped: "error.main", unknown: "error.main",
};

const FEATURE_BADGE: Record<FeatureState, StateBadgeState> = {
  merged: "done", approved: "done", merging: "running", landing: "running", "in-review": "waiting",
  "in-progress": "running", ready: "idle", blocked: "cancelled", conflict: "failed", stopped: "failed", unknown: "failed",
};

/** The story's state (the machine's layer 2, then its branch's layer-1 state) as a badge. */
const STORY_BADGE: Record<string, StateBadgeState> = {
  ...FEATURE_BADGE, planned: "idle", collecting: "running", refresh: "running", qa: "waiting", failed: "failed", "": "idle",
};

const live = (action: StoryAction | null) => action !== null && (action.status === "queued" || action.status === "running");

/**
 * `/stories/:key` — **a story's page** (JSW-73): the request planned as a story, its features as a graph in their
 * "depends on" order (Jira's Blocks links), each with its state as the plugin's story machine (`repos.sh story`, JSW-92)
 * last read it, its latest run and a Start once the machine would cut it (or it is cut with no executor run yet); the order edited here (written to Jira); the story's own worktree and QA
 * once every feature merged; and **Land into development**, the user's, like the landing screen's Merge. The plan is
 * read in the background (a sync, Read again, a run or a landing of the story's ending): this page only reads what was
 * kept. Its events make it read again.
 */
export default function StoryMain() {
  const { t, i18n } = useTranslation();
  const staff = useIsStaff();
  const { key = "" } = useParams();
  usePageTitle(key || undefined);
  const loaded = useLoad(() => getStory(key), `story:${key}`);
  const [latest, setLatest] = useState<{ key: string; data: Story } | null>(null);
  const story = latest?.key === key ? latest.data : loaded.data;
  const [refused, setRefused] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const read = () => getStory(key).then((data) => setLatest({ key, data }), () => undefined);

  const keys = new Set([key, ...(story?.features ?? []).map((f) => f.key)]);
  const going = story !== undefined && (live(story.reading) || live(story.cutting) || story.features.some((f) => live(f.starting)));
  useEventRefresh(
    (event) => !isActivity(event) && (keys.has(event.issue_key) || event.type.startsWith("story")),
    () => void read(),
    { active: going, fallbackMs: LIVE_POLL_MS },
  );

  if (story === undefined && loaded.loading) return <LoadingLine testId="story-loading">{t("story.loading")}</LoadingLine>;
  if (story === undefined) {
    const missing = loaded.error instanceof ApiError && loaded.error.status === 404;
    return <InlineAlert severity={missing ? "warning" : "error"} testId="story-error">{missing ? t("story.notFound", { key }) : t("story.error")}</InlineAlert>;
  }

  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const act = (call: () => Promise<unknown>) => {
    setBusy(true);
    setRefused(null);
    // Resolves to whether the call went through: a refused one shows its reason and keeps what the user picked.
    return call().then(async () => { await read(); return true; }, (cause: unknown) => { setRefused(refusalText(cause)); return false; })
      .finally(() => setBusy(false));
  };
  const merged = new Set(story.features.filter((f) => f.state === "merged").map((f) => f.key));
  const stateWord = (f: StoryFeature) => (f.state === "" ? t("story.notRead") : t(`story.feature.${f.state}`));

  const nodes: DagNode[] = story.features.map((f) => ({
    id: f.key,
    heading: <Link component={RouterLink} to={`/issues/${f.key}`} dir="ltr" data-testid={`story-feature-${f.key}-link`}>{f.key}</Link>,
    title: f.summary || f.key,
    tone: f.state === "" ? "text.disabled" : FEATURE_TONE[f.state],
    waiting: f.state === "blocked",
    badge: <StateBadge state={f.state === "" ? "idle" : FEATURE_BADGE[f.state]} label={stateWord(f)} variant="text" testId={`story-feature-${f.key}-state`} />,
    meta: f.state === "blocked" && f.depends_on.length > 0
      ? t("story.waitsFor", { keys: f.depends_on.filter((d) => !merged.has(d)).join(", ") || f.depends_on.join(", ") })
      : f.run !== null ? t("story.lastRun", { kind: t(`story.runKind.${f.run.kind}`, { defaultValue: f.run.kind }), status: f.run.outcome || f.run.status })
        : f.reason,
    action: f.starting !== null
      ? <StateBadge state="running" label={t("story.starting")} variant="text" testId={`story-feature-${f.key}-starting`} />
      : f.startable && staff
        ? <Button size="small" variant="contained" disabled={busy} onClick={() => void act(() => startFeature(key, f.key))} data-testid={`story-feature-${f.key}-start`}>{t("story.start")}</Button>
        : undefined,
  }));
  const edges = story.edges.map((e) => ({ ...e, met: merged.has(e.from) }));

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2, minHeight: 0 }}>
      <ScreenHeader
        title={t("story.title", { key })}
        subtitle={<span dir="auto" data-testid="story-summary">{story.summary}</span>}
        actions={
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
            <IssueStatusChip status={story.status} testId="story-status" />
            <Button variant="outlined" component={RouterLink} to={`/issues/${key}`} data-testid="story-issue-link">{t("story.issuePage")}</Button>
          </Stack>
        }
      />
      <SignInHint text={t("story.signIn")} testId="story-sign-in-hint" />
      {refused !== null && (
        <InlineAlert severity="error" title={t("story.refused")} testId="story-refused"><span dir="auto">{refused}</span></InlineAlert>
      )}

      <Paper variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1 }} data-testid="story-plan">
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
          <StateBadge state={STORY_BADGE[story.state] ?? "idle"} label={story.state === "" ? t("story.notRead") : t(`story.state.${story.state}`)} testId="story-state" />
          {story.reason !== "" && <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }} data-testid="story-reason">{story.reason}</Typography>}
          <Box sx={{ flexGrow: 1 }} />
          <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid="story-read-at">
            {live(story.reading) ? t("story.reading") : story.read_at !== null ? t("story.readAt", { when: when(story.read_at) }) : t("story.neverRead")}
          </Typography>
          {staff && (
            <Button size="small" variant="outlined" disabled={busy || live(story.reading)} onClick={() => void act(() => readStory(key))} data-testid="story-read">
              {t("story.readAgain")}
            </Button>
          )}
        </Stack>
        {story.branch !== "" && (
          <Typography variant="body2" data-testid="story-branch">{t("story.branch")} <Box component="code" dir="ltr">{story.branch}</Box></Typography>
        )}
        {story.notices.length > 0 && (
          <InlineAlert severity="info" title={t("story.readyForDone")} testId="story-ready-for-done">
            <span dir="ltr">{story.notices.join(", ")}</span>{" "}{t("story.readyForDoneHint")}
          </InlineAlert>
        )}
        {story.plan_error !== "" && (
          <InlineAlert severity="warning" title={t("story.planError")} testId="story-plan-error"><span dir="auto">{story.plan_error}</span></InlineAlert>
        )}
        <DagGraph
          nodes={nodes}
          edges={edges}
          label={t("story.features")}
          dependsText={(ids) => (ids.length > 0 ? t("story.dependsOn", { keys: ids.join(", ") }) : "")}
          emptyLabel={t("story.noFeatures")}
          start={{ title: t("story.cap.start"), caption: t("story.cap.startCaption") }}
          end={{ title: t("story.cap.end"), caption: t("story.cap.endCaption"), waiting: !story.worktree_due }}
          testId="story-dag"
        />
      </Paper>

      <OrderSection story={story} staff={staff} busy={busy} act={act} />
      <StartPolicy story={story} staff={staff} busy={busy} act={act} />
      <QaSection story={story} staff={staff} busy={busy} act={act} when={when} />
      <LandSection story={story} staff={staff} busy={busy} act={act} when={when} />

      {story.actions.length > 0 && (
        <Box data-testid="story-steps">
          <Typography variant="subtitle2" component="h2">{t("story.steps")}</Typography>
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }}>
            {story.actions.map((a) => (
              <li key={a.id} data-testid={`story-step-${a.id}`}>
                <Typography variant="body2">
                  {t(`story.step.${a.kind}`, { target: a.target, ...(a.args ?? {}) })} · {t(`story.stepStatus.${a.status}`)} · {when(a.created)}
                  {a.error !== "" && <Box component="span" dir="auto" sx={{ color: "error.main" }}> · {a.error}</Box>}
                </Typography>
              </li>
            ))}
          </Box>
        </Box>
      )}

      {story.request !== null && (
        <Box data-testid="story-request">
          <Typography variant="subtitle2" component="h2">
            {t("story.request")}{" "}
            <Link component={RouterLink} to={`/projects/${story.request.project}/backlog?request=${story.request.id}`}>
              <span dir="auto">{story.request.title}</span>
            </Link>
          </Typography>
          {story.request.text !== "" && (
            <Box sx={{ borderInlineStart: 3, borderColor: "divider", paddingInlineStart: 1.5 }}>
              <MarkdownText markdown={story.request.text} headingOffset={3} dense testId="story-request-text" />
            </Box>
          )}
        </Box>
      )}
    </Box>
  );
}

type SectionProps = { story: Story; staff: boolean; busy: boolean; act: (call: () => Promise<unknown>) => Promise<boolean> };

/** The order: each "depends on" edge, removable; a new one added. Written to Jira (the user's, or the lead's). */
function OrderSection({ story, staff, busy, act }: SectionProps) {
  const { t } = useTranslation();
  const [feature, setFeature] = useState("");
  const [dependsOn, setDependsOn] = useState("");
  const options = story.features.map((f) => ({ value: f.key, label: `${f.key} ${f.summary}` }));
  return (
    <Box data-testid="story-order">
      <Typography variant="subtitle2" component="h2">{t("story.order")}</Typography>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("story.orderHelp")}</Typography>
      {story.edges.length === 0 ? (
        <Typography variant="body2" data-testid="story-order-none">{t("story.noEdges")}</Typography>
      ) : (
        <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }}>
          {story.edges.map((e) => (
            <Box component="li" key={`${e.from}-${e.to}`} data-testid={`story-edge-${e.to}-${e.from}`}>
              <Stack direction="row" sx={{ alignItems: "center", gap: 0.5 }}>
                <Typography variant="body2">{t("story.edge", { feature: e.to, dependsOn: e.from })}</Typography>
                {staff && (
                  <IconAction label={t("story.removeEdge", { feature: e.to, dependsOn: e.from })} disabled={busy}
                    onClick={() => void act(() => editStoryEdge(story.key, e.to, e.from, "remove"))} testId={`story-edge-${e.to}-${e.from}-remove`}>
                    <CloseRoundedIcon fontSize="small" />
                  </IconAction>
                )}
              </Stack>
            </Box>
          ))}
        </Box>
      )}
      {staff && story.features.length > 1 && (
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 1 }}>
          <Box sx={{ minWidth: 220 }}>
            <SelectField label={t("story.edgeFeature")} value={feature} onChange={setFeature} options={options} optionDir="auto" fullWidth testId="story-edge-feature" />
          </Box>
          <Typography variant="body2">{t("story.dependsOnWord")}</Typography>
          <Box sx={{ minWidth: 220 }}>
            <SelectField label={t("story.edgeDependsOn")} value={dependsOn} onChange={setDependsOn} options={options.filter((o) => o.value !== feature)} optionDir="auto" fullWidth testId="story-edge-depends-on" />
          </Box>
          <Button size="small" variant="outlined" disabled={busy || feature === "" || dependsOn === "" || feature === dependsOn}
            onClick={() => void act(() => editStoryEdge(story.key, feature, dependsOn, "add")).then((done) => { if (done) { setFeature(""); setDependsOn(""); } })}
            data-testid="story-edge-add">
            {t("story.addEdge")}
          </Button>
        </Stack>
      )}
    </Box>
  );
}

/** Who starts a ready feature: the user's Start (the default), or the app by itself (the story's start-features grant). */
function StartPolicy({ story, staff, busy, act }: SectionProps) {
  const { t } = useTranslation();
  return (
    <Box data-testid="story-start-policy">
      <RadioGroupField
        label={t("story.startPolicy.label")}
        value={story.start_policy}
        onChange={(value) => void act(() => setGrant(story.project, { scope: START_SCOPE, level: "issue", issue_key: story.key, allow: value === "auto" }))}
        options={[{ value: "button", label: t("story.startPolicy.button") }, { value: "auto", label: t("story.startPolicy.auto") }]}
        help={t(`story.startPolicy.help.${story.start_policy}`)}
        row
        disabled={!staff || busy}
        testId="story-start-policy-choice"
      />
    </Box>
  );
}

/**
 * **The story's QA** (JSW-92): the project's setting as the machine read it and the round; the open findings, each
 * dismissable with a reason; the failed round's fixes feature (Confirm fixes) and the fixes features it produced; Land
 * without passing QA, with a reason; every QA run of the story, each opening in its QA tab (its steps, screenshots,
 * report and the findings it checked). The buttons are the user's: each runs the plugin's command through the app's
 * confirmed entry, so it is the user's click the plugin confirms (D16).
 */
function QaSection({ story, staff, busy, act, when }: SectionProps & { when: (v: string) => string }) {
  const { t } = useTranslation();
  const [dismissing, setDismissing] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [overriding, setOverriding] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  const fixes = story.features.filter((f) => f.kind === "fixes");
  const passed = story.qa_result === "passed";
  const run = (command: Parameters<typeof storyCommand>[1], args: Record<string, unknown>, done: () => void) =>
    void act(() => storyCommand(story.key, command, args)).then((ok) => { if (ok) done(); });
  return (
    <Box data-testid="story-qa">
      <Typography variant="subtitle2" component="h2">{t("story.qa.title")}</Typography>
      <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="story-qa-setting">
        {story.qa === "" ? t("story.qa.notRead") : t("story.qa.setting", { qa: t(`story.qa.mode.${story.qa}`), round: story.round, rounds: story.rounds })}
        {story.qa_result !== "" && <> · {t("story.qa.result", { result: story.qa_result })}</>}
        {" · "}<Link component={RouterLink} to={`/projects/${story.project}/setup/merging#setup-story-qa`} data-testid="story-qa-settings-link">{t("story.qa.settings")}</Link>
      </Typography>

      <Box sx={{ mt: 1 }} data-testid="story-findings">
        <Typography variant="body2" sx={{ fontWeight: 600 }}>{t("story.qa.findings", { count: story.findings.length })}</Typography>
        {story.findings.length > 0 && (
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }}>
            {story.findings.map((f) => (
              <Box component="li" key={f.id} data-testid={`story-finding-${f.id}`}>
                <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
                  <Typography variant="body2" dir="auto">{f.first}</Typography>
                  {staff && dismissing !== f.id && (
                    <Button size="small" disabled={busy} onClick={() => { setDismissing(f.id); setReason(""); }} data-testid={`story-finding-${f.id}-dismiss`}>
                      {t("story.qa.dismiss")}
                    </Button>
                  )}
                </Stack>
                {staff && dismissing === f.id && (
                  <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 0.5 }}>
                    <Box sx={{ minWidth: 320 }}>
                      <TextInputField label={t("story.qa.reason")} value={reason} onChange={setReason} testId={`story-finding-${f.id}-reason`} />
                    </Box>
                    <Button size="small" variant="contained" disabled={busy || reason.trim() === ""}
                      onClick={() => run("dismiss", { finding: f.id, reason: reason.trim() }, () => setDismissing(null))}
                      data-testid={`story-finding-${f.id}-dismiss-confirm`}>
                      {t("story.qa.dismissConfirm")}
                    </Button>
                    <Button size="small" disabled={busy} onClick={() => setDismissing(null)}>{t("story.qa.cancel")}</Button>
                  </Stack>
                )}
              </Box>
            ))}
          </Box>
        )}
      </Box>

      {(story.action === "confirm-fixes" || fixes.length > 0) && (
        <Box sx={{ mt: 1 }} data-testid="story-fixes">
          {story.action === "confirm-fixes" && (
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Typography variant="body2">{t("story.qa.fixesDue")}</Typography>
              {staff && (
                <Button size="small" variant="contained" disabled={busy} onClick={() => run("confirm-fixes", {}, () => undefined)} data-testid="story-confirm-fixes">
                  {t("story.qa.confirmFixes")}
                </Button>
              )}
            </Stack>
          )}
          {fixes.map((f) => (
            <Typography key={f.key} variant="body2" data-testid={`story-fixes-${f.key}`}>
              {t("story.qa.fixesFeature")}{" "}
              <Link component={RouterLink} to={`/issues/${f.key}`} dir="ltr">{f.key}</Link> · {f.state === "" ? t("story.notRead") : t(`story.feature.${f.state}`)}
            </Typography>
          ))}
        </Box>
      )}

      {staff && story.qa !== "" && story.qa !== "off" && !passed && story.state !== "merged" && (
        <Box sx={{ mt: 1 }} data-testid="story-override">
          {!overriding ? (
            <Button size="small" variant="outlined" color="warning" disabled={busy} onClick={() => { setOverriding(true); setOverrideReason(""); }} data-testid="story-override-open">
              {t("story.qa.override")}
            </Button>
          ) : (
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Box sx={{ minWidth: 360 }}>
                <TextInputField label={t("story.qa.overrideReason")} value={overrideReason} onChange={setOverrideReason} testId="story-override-reason" />
              </Box>
              <Button size="small" variant="contained" color="warning" disabled={busy || overrideReason.trim() === ""}
                onClick={() => run("override", { reason: overrideReason.trim() }, () => setOverriding(false))} data-testid="story-override-confirm">
                {t("story.qa.overrideConfirm")}
              </Button>
              <Button size="small" disabled={busy} onClick={() => setOverriding(false)}>{t("story.qa.cancel")}</Button>
            </Stack>
          )}
        </Box>
      )}

      <Box sx={{ mt: 1 }} data-testid="story-qa-runs">
        <Typography variant="body2" sx={{ fontWeight: 600 }}>{t("story.qa.runs")}</Typography>
        {story.qa_runs.length === 0 ? (
          <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="story-qa-runs-none">{t("story.qa.noRuns")}</Typography>
        ) : (
          <Box component="ul" sx={{ m: 0, paddingInlineStart: 3 }}>
            {story.qa_runs.map((r) => (
              <li key={r.id} data-testid={`story-qa-run-${r.id}`}>
                <Typography variant="body2">
                  <Link component={RouterLink} to={`/issues/${story.key}/qa`}>{t("story.qa.run", { id: r.id })}</Link>
                  {" · "}{r.plan === "findings" ? t("story.qa.planFindings") : r.plan !== "" ? t("story.qa.planOf", { feature: r.plan }) : t("story.qa.planNone")}
                  {" · "}{r.outcome || r.status} · {when(r.created)}
                  {r.marker !== "" && <Box component="span" dir="auto" sx={{ color: "text.secondary" }}> · {r.marker}</Box>}
                </Typography>
              </li>
            ))}
          </Box>
        )}
      </Box>
    </Box>
  );
}

/**
 * The landing lock held for the story (JSW-92: `repos.sh story`'s hold= line, never a reason): since when, and the
 * user's Release with a reason (a stopped or abandoned story), the plugin's release-hold through the confirmed entry.
 */
function HoldLine({ story, staff, busy, act, when }: SectionProps & { when: (v: string) => string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const hold = story.hold;
  if (hold === null) return null;
  const text = hold.since === ""
    ? t(hold.state === "held" ? "story.hold.heldNoTime" : "story.hold.expiredNoTime")
    : t(hold.state === "held" ? "story.hold.held" : "story.hold.expired", { since: when(hold.since) });
  return (
    <Box sx={{ mt: 1 }} data-testid="story-hold" data-state={hold.state}>
      <Typography variant="body2" sx={{ color: hold.state === "held" ? "warning.main" : "text.secondary" }} data-testid="story-hold-text">{text}</Typography>
      {staff && (!open ? (
        <Button size="small" variant="outlined" disabled={busy} onClick={() => { setOpen(true); setReason(""); }} sx={{ mt: 0.5 }} data-testid="story-hold-release">
          {t("story.hold.release")}
        </Button>
      ) : (
        <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 0.5 }}>
          <Box sx={{ minWidth: 360 }}>
            <TextInputField label={t("story.hold.reason")} value={reason} onChange={setReason} testId="story-hold-reason" />
          </Box>
          <Button size="small" variant="contained" disabled={busy || reason.trim() === ""}
            onClick={() => void act(() => storyCommand(story.key, "release-hold", { reason: reason.trim() })).then((ok) => { if (ok) setOpen(false); })}
            data-testid="story-hold-release-confirm">
            {t("story.hold.releaseConfirm")}
          </Button>
          <Button size="small" disabled={busy} onClick={() => setOpen(false)}>{t("story.hold.cancel")}</Button>
        </Stack>
      ))}
    </Box>
  );
}

/** The story's own worktree, its QA, and Land into development (the user's; an agent's only under its grant). */
function LandSection({ story, staff, busy, act, when }: SectionProps & { when: (v: string) => string }) {
  const { t } = useTranslation();
  return (
    <Box data-testid="story-land">
      <Typography variant="subtitle2" component="h2">{t("story.landing")}</Typography>
      {story.instance === null ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="story-no-worktree">
          {live(story.cutting) ? t("story.cutting") : t("story.noWorktree")}
        </Typography>
      ) : (
        <Stack sx={{ gap: 0.5 }}>
          <Typography variant="body2" data-testid="story-worktree">
            {t("story.worktree")} <Box component="code" dir="ltr">{story.instance.worktree_path}</Box>{" · "}
            <Link component={RouterLink} to={`/issues/${story.key}/qa`}>{t("story.qaRuns")}</Link>
          </Typography>
          {story.qa_plans.length > 0 && (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid="story-qa-plans">
              {t("story.qaPlans", { plans: story.qa_plans.map((p) => p.feature).join(", ") })}
            </Typography>
          )}
          {story.qa_untested.map((u) => (
            <Typography key={u.feature} variant="body2" dir="auto" sx={{ color: u.owed ? "warning.main" : "text.secondary" }}
              data-testid="story-qa-untested">
              {t("story.qaUntested", { feature: u.feature, why: u.why })}
            </Typography>
          ))}
        </Stack>
      )}
      {story.landing !== null && <LandingLine landing={story.landing} when={when} testId="story-landing" />}
      {story.hold !== null && <HoldLine story={story} staff={staff} busy={busy} act={act} when={when} />}
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", mt: 1 }}>
        {staff && (
          <Button variant="contained" disabled={busy || story.land_refusal !== ""} onClick={() => void act(() => landStory(story.key))} data-testid="story-land-button">
            {t("story.land")}
          </Button>
        )}
        {story.land_refusal !== "" && story.state !== "merged" && (
          <Typography variant="caption" dir="auto" sx={{ color: "text.secondary" }} data-testid="story-land-refusal">{story.land_refusal}</Typography>
        )}
      </Stack>
    </Box>
  );
}
