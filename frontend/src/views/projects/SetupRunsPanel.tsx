import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import EditNoteRoundedIcon from "@mui/icons-material/EditNoteRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import type { CheckRow, SetupRun, SetupRunKind, SetupRuns, StatusCheck } from "../../api/setup";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import TranscriptView from "../shared/TranscriptView";
import RunAsks, { Decided } from "./AskCards";
import { RunActivityLine, RunLimitNotice, RunNotices, RunScheduled } from "./RunActivity";
import { RoomNote, RunContextLimit } from "./RunContextLimit";
import { reportNote } from "./followup";
import { runBadge } from "./runActivityState";
import RunProfileField, { RunCostLine, RunProfileText } from "./RunProfileField";
import ProjectReleases from "./ProjectReleases";
import { stoppedShort, useGoOnDraft } from "./goOn";
import RunStopped from "./RunStopped";
import SurveyDocument from "./SurveyDocument";
import UnfinishedSubagents from "./UnfinishedSubagents";
import { isLive, isStopping, useSetupRun } from "./useSetupRun";

const OUTCOME: Record<Exclude<SetupRun["outcome"], "">, StateBadgeState> = {
  written: "done", untried: "waiting", skipped: "done", not_written: "waiting",
  // JSW-132: the build's trial still failed after its fix rounds: a failed run, its branch kept for the next build.
  trial_failed: "failed",
  // A reviewer's verdicts (slice 6c): never a Setup step's outcome.
  approved: "done", changes_requested: "failed", record_invalid: "failed",
  // The executor in resolve mode (JSW-33): never a Setup step's outcome either.
  resolved: "done", not_resolved: "failed",
  // JSW-47: stopped on the usage limit, an interruption (the run's panel offers its resume).
  limit_stopped: "waiting",
  // Its context limit: an interruption too, its report says what is left.
  context_limit: "waiting",
  // A QA run's (JSW-51): never a Setup step's outcome either.
  qa_passed: "done", qa_failed: "failed", qa_incomplete: "waiting", qa_not_needed: "idle",
  // A convert run's (JSW-123): never a Setup step's outcome either.
  converted: "done", not_converted: "failed",
  // An assigner run's, once its issues are read from Jira (JSW-128): never a Setup step's outcome either.
  planned: "done", unmarked: "waiting", asked: "waiting", no_issues: "failed",
};

type Props = { slug: string; initial: SetupRuns; staff: boolean; check: StatusCheck | null };

/** The statuscheck row that says what each skill left in the main checkout (none for the release: its Releases say). */
const REPO_ROW: Partial<Record<SetupRunKind, string>> = { survey: "stack_doc", stack: "stack" };

const repoRow = (check: StatusCheck | null, kind: SetupRunKind): CheckRow | null =>
  REPO_ROW[kind] === undefined ? null : check?.sections.flatMap((s) => s.rows).find((r) => r.name === REPO_ROW[kind]) ?? null;

/**
 * **The stack** (docs/onboarding.md §6.1): the stack plugin's three skills (JSW-132, JSW-143), run headless from
 * here — `/stack:survey` writes `stack.d/STACK.md`, `/stack:build` builds `./stack` from it once that is
 * merged, `/stack:release` writes the release workflows (the project's releases shown read-only beside it). Each commits on a local branch and never pushes; the app delivers the branch as a PR at the
 * run's end, and merging it is the confirmation, on GitHub. One run at a time per project. A build whose
 * trial still fails says where, and the two ways on. A run asks the human here (slice 4b): its questions and the tools it may not use
 * without them come up as cards on its step, and it waits for the answer.
 *
 * What a step's skill left in the repo is statuscheck's say (its `stack_doc` and `stack` rows, as
 * of the latest check), not the app's: a skill run from a terminal counts as much as one run here.
 */
export default function SetupRunsPanel({ slug, initial, staff, check }: Props) {
  const { t } = useTranslation();
  const survey = useSetupRun(slug, "survey", initial.survey);
  const stack = useSetupRun(slug, "stack", initial.stack);
  const release = useSetupRun(slug, "release", initial.release ?? null);
  const anyLive = isLive(survey.run) || isLive(stack.run) || isLive(release.run);
  return (
    <Box component="section" aria-labelledby="setup-runs-title" data-testid="setup-runs">
      <Typography variant="h6" component="h2" id="setup-runs-title" sx={{ mb: 1 }}>{t("setup.runs.title")}</Typography>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("setup.runs.intro")}</Typography>
      <InlineAlert severity="info" testId="setup-runs-asks">{t("setup.runs.asks")}</InlineAlert>
      <Stack sx={{ gap: 3, mt: 2 }}>
        <RunStep kind="survey" follow={survey} staff={staff} othersLive={anyLive && !survey.live} repo={repoRow(check, "survey")} />
        <RunStep kind="stack" follow={stack} staff={staff} othersLive={anyLive && !stack.live} repo={repoRow(check, "stack")} />
        <RunStep kind="release" follow={release} staff={staff} othersLive={anyLive && !release.live} repo={repoRow(check, "release")} />
      </Stack>
    </Box>
  );
}

type StepProps = { kind: SetupRunKind; follow: ReturnType<typeof useSetupRun>; staff: boolean; othersLive: boolean; repo: CheckRow | null };

function RunStep({ kind, follow, staff, othersLive, repo }: StepProps) {
  const { t, i18n } = useTranslation();
  const [asking, setAsking] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [note, setNote] = useState("");
  const [profile, setProfile] = useState<number | null>(null);
  const [revising, setRevising] = useState(false);
  const [changes, setChanges] = useState("");
  const { run, entries, asks, live, error, busy, start, cancel, answer, revise, goOn, resume, resumeSubagents, slug } = follow;
  // How it goes on, as the server says it (JSW-177): a step that stopped short has its box, one that finished takes changes.
  const way = run !== null && !live ? run.go_on : null;
  const noRoom = run?.room?.state === "none";
  const stopped = run !== null && way !== null && stoppedShort(run) && !(run.outcome === "context_limit" && noRoom);
  const [message, setMessage] = useGoOnDraft(run);
  // A decided question or permission is drawn under the tool call that raised it.
  const placed = useMemo(() => new Set(entries.flatMap((e) => (e.kind === "tool" && e.id !== "" ? [e.id] : []))), [entries]);
  const afterTool = (toolId: string) => {
    const decided = asks.filter((a) => a.tool_use_id === toolId && a.status !== "pending");
    if (decided.length === 0) return null;
    return (
      <Box component="ul" sx={{ m: 0, mt: 0.5, paddingInlineStart: 2.5 }}>
        {decided.map((a) => <Decided key={a.id} ask={a} testId={`${id}-asks-${a.id}`} />)}
      </Box>
    );
  };
  const when = (v: string | null) => (v === null ? "" : new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v)));
  const id = `setup-run-${kind}`;

  return (
    <Box aria-labelledby={`${id}-title`} role="group" data-testid={id}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 0.5 }}>
        <Typography variant="subtitle1" component="h3" id={`${id}-title`} sx={{ fontWeight: 600 }}>{t(`setup.runs.${kind}.title`)}</Typography>
        {run !== null && (
          <StateBadge state={runBadge(run, t).state} label={runBadge(run, t).label} testId={`${id}-status`} />
        )}
        {run !== null && run.outcome !== "" && run.outcome !== "limit_stopped" && run.outcome !== "context_limit" && (
          <StateBadge state={OUTCOME[run.outcome]} label={t(`setup.runs.outcome.${run.outcome}`)} variant="text" testId={`${id}-outcome`} />
        )}
        <Box sx={{ flexGrow: 1 }} />
        {staff && live && !isStopping(run) && (
          <Button variant="outlined" color="error" startIcon={<StopRoundedIcon />} onClick={() => setStopping(true)} disabled={busy} data-testid={`${id}-cancel`}>
            {t("setup.runs.cancel")}
          </Button>
        )}
        {staff && run !== null && run.revisable && way?.how === "changes" && !noRoom && (
          <Button variant="outlined" startIcon={<EditNoteRoundedIcon />} onClick={() => setRevising(true)} disabled={busy || othersLive} data-testid={`${id}-revise`}>
            {t("setup.runs.revise")}
          </Button>
        )}
        {staff && !live && (
          <Button variant="outlined" startIcon={<PlayArrowRoundedIcon />} onClick={() => setAsking(true)} disabled={busy || othersLive} data-testid={`${id}-run`}>
            {t(`setup.runs.${kind}.run`)}
          </Button>
        )}
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t(`setup.runs.${kind}.intro`)}</Typography>
      {kind === "survey" && <SurveyDocument slug={slug} testId={`${id}-document`} />}
      {kind === "release" && <ProjectReleases slug={slug} testId={`${id}-releases`} />}
      {repo !== null && (
        <Typography variant="body2" sx={{ mb: 1 }} data-testid={`${id}-repo`}>
          {t("setup.runs.inRepo")}{" "}
          <Box component="span" dir="ltr" sx={{ fontWeight: 600 }}>{repo.detail}</Box>
        </Typography>
      )}
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.runs.refused")} testId={`${id}-refused`}>
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {run === null ? (
        <Typography sx={{ color: "text.secondary" }} data-testid={`${id}-none`}>{t("setup.runs.none")}</Typography>
      ) : (
        <Stack sx={{ gap: 1 }}>
          <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${id}-meta`}>
            {run.finished !== null
              ? t("setup.runs.finished", { when: when(run.finished) })
              : run.status === "queued" || run.status === "running" ? t(`setup.runs.live.${run.status}`) : t("setup.runs.ending")}
            {run.requested_by !== "" && ` · ${t("setup.runs.by", { who: run.requested_by })}`}
            {" · "}<RunProfileText run={run} testId={`${id}-profile`} />
            <RunCostLine run={run} testId={`${id}-cost`} />
          </Typography>
          <RunActivityLine run={run} testId={`${id}-activity`} />
          <RunNotices run={run} testId={`${id}-notice`} />
          {run.outcome === "context_limit" && !live && (
            <RunContextLimit
              run={run}
              onStartFresh={(report) => { setNote(reportNote(run.id, report)); setAsking(true); }}
              disabled={!staff || busy || othersLive}
              testId={`${id}-context-limit`}
            />
          )}
          <RunScheduled run={run} onResumeNow={staff ? () => void resume(true, run.revises ?? undefined) : undefined} disabled={busy} testId={`${id}-scheduled`} />
          <RunLimitNotice run={run} canResume={!live && run.resumable === true} disabled={!staff || busy} onResume={(now) => void resume(now)} testId={`${id}-limit`} />
          <UnfinishedSubagents run={run} onAsk={!live && run.revisable ? resumeSubagents : undefined} disabled={!staff || busy} resumes={!live && (run.resumable === true || (stopped && run.revisable))} testId={`${id}-unfinished`} />
          {run.revises !== null && (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${id}-revises`}>{t(run.continues === true ? "setup.runs.goOn.continues" : "setup.runs.revises", { id: run.revises })}</Typography>
          )}
          {run.note !== "" && (
            <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }} data-testid={`${id}-note`}>
              {t(run.revises === null ? "setup.runs.noteShown" : run.continues === true ? "setup.runs.goOn.said" : "setup.runs.changesShown", { note: run.note })}
            </Typography>
          )}
          {run.pr_url !== "" && (
            <Typography variant="body2" data-testid={`${id}-pr`}>
              {t("setup.runs.pr")}{" "}
              <Link href={run.pr_url} target="_blank" rel="noreferrer" dir="ltr">{run.pr_url}</Link>
            </Typography>
          )}
          {run.outcome === "trial_failed" && (
            <InlineAlert
              severity="error"
              title={t("setup.runs.trialFailed.title", { step: run.trial_step ?? "" })}
              testId={`${id}-trial-failed`}
            >
              <Typography variant="body2">{t("setup.runs.trialFailed.body", { branch: run.branch ?? "" })}</Typography>
              <Box component="ol" sx={{ m: 0, mt: 0.5, paddingInlineStart: 2.5 }}>
                <li data-testid={`${id}-trial-failed-again`}>{t("setup.runs.trialFailed.again", { branch: run.branch ?? "" })}</li>
                <li data-testid={`${id}-trial-failed-by-hand`}>
                  {t("setup.runs.trialFailed.byHand", { branch: run.branch ?? "" })}
                  {/* A command: left to right and on one line whatever the language (it scrolls rather than wraps). Only its
                      placeholders are translated, each isolated (bdi) so a right-to-left one keeps the command's order. */}
                  <Box
                    component="code"
                    dir="ltr"
                    data-testid={`${id}-trial-failed-command`}
                    sx={{ display: "block", mt: 0.5, fontFamily: "monospace", whiteSpace: "pre", overflowX: "auto", textAlign: "start" }}
                  >
                    {"bash <"}<bdi>{t("setup.runs.trialFailed.commandPlugin")}</bdi>{">/skills/_shared/scripts/stack-trial.sh --ref <"}
                    <bdi>{t("setup.runs.trialFailed.commandCommit")}</bdi>{">"}
                  </Box>
                </li>
              </Box>
            </InlineAlert>
          )}
          {run.pr_url === "" && (run.branch ?? "") !== "" && (
            <Typography variant="body2" data-testid={`${id}-branch`}>
              <span dir="ltr">{t("setup.runs.branch", { branch: run.branch })}</span>
            </Typography>
          )}
          {run.marker !== "" && (run.outcome === "not_written" || run.outcome === "untried") && (
            <InlineAlert
              severity="warning"
              title={t(run.outcome === "untried" ? "setup.runs.untried" : "setup.runs.notWritten")}
              testId={`${id}-marker`}
            >
              <span dir="ltr">{run.marker}</span>
            </InlineAlert>
          )}
          {stopped && (
            <RunStopped
              run={run}
              acts
              off={!staff || busy || othersLive}
              message={message}
              onMessage={setMessage}
              onContinue={(said) => void goOn(said)}
              onResume={(now) => void resume(now)}
              testId={`${id}-stopped`}
            />
          )}
          {!stopped && !noRoom && way !== null && way.how !== "start" && way.refused !== "" && (
            <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }} data-testid={`${id}-refusal`}>{way.refused}</Typography>
          )}
          {run.error !== "" && run.status !== "cancelled" && run.outcome !== "limit_stopped" && run.outcome !== "context_limit" && run.outcome !== "trial_failed" && (
            // A finished run with an error is one whose branch wasn't delivered (JSW-132): the skill's work is done.
            <InlineAlert severity="error" title={t(run.status === "done" ? "setup.runs.notDelivered" : run.started === null ? "setup.runs.neverStarted" : "setup.runs.failed")} testId={`${id}-error`}>
              <span dir="auto">{run.error}</span>
            </InlineAlert>
          )}
          <RunAsks asks={asks} staff={staff} onAnswer={answer} placed={placed} testId={`${id}-asks`} />
          <Box sx={{ maxHeight: 560, overflowY: "auto" }}>
            <TranscriptView
              entries={entries}
              live={live}
              label={t("setup.runs.transcript")}
              emptyText={live ? t("setup.runs.waiting") : t("setup.runs.noTranscript")}
              afterTool={afterTool}
              testId={`${id}-transcript`}
            />
          </Box>
        </Stack>
      )}
      <FormDialog
        open={asking}
        onClose={() => setAsking(false)}
        onSubmit={() => {
          setAsking(false);
          void start(note, profile);
          setNote("");
          setProfile(null);
        }}
        title={t(`setup.runs.${kind}.confirmTitle`)}
        submitLabel={t(`setup.runs.${kind}.confirmButton`)}
        cancelLabel={t("register.cancel")}
        testId={`${id}-confirm`}
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{t(`setup.runs.${kind}.confirm`)}</Typography>
        <TextInputField label={t("setup.runs.note")} helperText={t("setup.runs.noteHelp")} value={note} onChange={setNote} multiline dir="auto" testId={`${id}-note-input`} />
        <Box sx={{ mt: 2 }}>
          {/* A Setup step has no role: no project default, only a pick for this run. */}
          <RunProfileField slug={slug} role={null} value={profile} onChange={setProfile} testId={`${id}-profile-input`} />
        </Box>
      </FormDialog>
      <FormDialog
        open={revising}
        onClose={() => setRevising(false)}
        onSubmit={() => {
          setRevising(false);
          void revise(changes.trim());
          setChanges("");
        }}
        title={t("setup.runs.reviseTitle")}
        submitLabel={t("setup.runs.reviseButton")}
        cancelLabel={t("register.cancel")}
        submitDisabled={changes.trim() === ""}
        testId={`${id}-revise-confirm`}
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{t("setup.runs.reviseIntro")}</Typography>
        <Box sx={{ mb: 2, "&:empty": { display: "none" } }}><RoomNote room={run?.room} testId={`${id}-little-room`} /></Box>
        <TextInputField label={t("setup.runs.changes")} value={changes} onChange={setChanges} multiline rows={4} dir="auto" testId={`${id}-changes-input`} />
      </FormDialog>
      <ConfirmDialog
        open={stopping}
        onClose={() => setStopping(false)}
        onConfirm={() => {
          setStopping(false);
          void cancel();
        }}
        title={t("setup.runs.cancelTitle")}
        message={t("setup.runs.cancelConfirm")}
        confirmLabel={t("setup.runs.cancel")}
        cancelLabel={t("register.cancel")}
        testId={`${id}-cancel-confirm`}
      />
    </Box>
  );
}
