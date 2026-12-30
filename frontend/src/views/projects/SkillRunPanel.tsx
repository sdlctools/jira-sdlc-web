import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import EditNoteRoundedIcon from "@mui/icons-material/EditNoteRounded";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import RestartAltRoundedIcon from "@mui/icons-material/RestartAltRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import type { TeamRole } from "../../api/teams";
import type { SetupRun } from "../../api/setup";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import InstanceCopyHint from "../shared/InstanceCopyHint";
import SignInHint from "../shared/SignInHint";
import TranscriptView from "../shared/TranscriptView";
import RunAsks, { Decided } from "./AskCards";
import FollowupChoice from "./FollowupChoice";
import { freshNote, reportNote } from "./followup";
import { RunActivityLine, RunLimitNotice, RunNotices, RunScheduled } from "./RunActivity";
import { RoomNote, RunContextLimit } from "./RunContextLimit";
import { runBadge } from "./runActivityState";
import { GO_ON, stoppedShort, useGoOnDraft, type GoOnDraft } from "./goOn";
import RunStopped, { StartOverButton } from "./RunStopped";
import RunProfileField, { RunAllowedTools, RunCostLine, RunProfileText } from "./RunProfileField";
import UnfinishedSubagents from "./UnfinishedSubagents";
import { isStopping, useRun, type RunSource } from "./useSetupRun";

/** The words a skill's panel uses (the screen's translations), and what its start asks for. */
export type SkillRunTexts = {
  title: string;
  intro: string;
  none: string;
  run: string;
  confirmTitle: string;
  confirm: string;
  confirmButton: string;
  inputLabel: string;
  inputHelp: string;
  /** The start needs the input (the assigner's request), or it is an optional note (the executor's). */
  inputRequired: boolean;
  /** How the run's input reads on it ("Note: …", "Request: …"). */
  noteShown: (note: string) => string;
  cancelConfirm: string;
};

/** The follow-up's words: "Ask for changes…", or the assigner's "Reply…". */
export type SkillReviseTexts = {
  revise: string;
  reviseTitle: string;
  reviseIntro: string;
  reviseButton: string;
  changesLabel: string;
};

/**
 * **A skill whose finished runs can stop short too** (backlog 935: a conversion that ended without converting). Every
 * skill's run that stopped says so in one box with its way on in it (`RunStopped`, JSW-177); this one adds its own words, and
 * Start over beside Continue, which takes the place of the start button: that is then the first run's alone. A run stopped
 * on the usage limit keeps its own resume, with Start over under it.
 */
export type SkillGoOn = {
  /** Why the run stopped short, in the skill's words; null when it didn't. */
  why: (run: SetupRun) => ReactNode;
  /** Its badge's word for a run that finished but stopped short ("Not converted"), which "Finished" would call done. */
  badge: string;
  draft: GoOnDraft | null;
  onDraft: (draft: GoOnDraft) => void;
  /** Start over's confirmation: its title, and what a second run from the top may do twice. */
  overTitle: string;
  overWarning: string;
};

type Props = {
  slug: string;
  initial: SetupRun | null;
  source: RunSource;
  /** The skill's role: its team's profile for it applies unless staff pick another for the run (JSW-20, JSW-61). */
  role: TeamRole;
  /** A staff user is signed in: without one the actions are shown disabled, with a sign-in hint (JSW-25). */
  staff: boolean;
  /** The run is history here (an earlier run on the issue view, or no worktree to run in): no action is offered. */
  readOnly?: boolean;
  /** `false` inside a row that already names the run and its state (the issue view's runs): no title, no badge. */
  heading?: boolean;
  /** Why a new run can't start now, said on the disabled button ("" = it can). */
  blocked?: string;
  /** Why this app doesn't act on the run at all (JSW-29: an instance, on a worktree not its own): every action shows
   * disabled, with `text` (else the row's hint) under it and `reason` its tooltip. */
  copy?: { reason: string; text?: string };
  /** A new run starts from this panel (the default); `false` where only the shown run is followed (the issue view's
   * assigner run: its project plans work, an issue doesn't). */
  startable?: boolean;
  /** How the run's input reads, when it is more than a line of text (the assigner's request, in Markdown); a
   * follow-up's changes stay text. Absent: `texts.noteShown`. */
  renderNote?: (note: string, testId: string) => ReactNode;
  /** What the run made, under its meta (the assigner's issues). */
  result?: (run: SetupRun) => ReactNode;
  onChanged: () => void;
  headingLevel?: "h3" | "h4";
  testId: string;
} & ({ texts: SkillRunTexts & SkillReviseTexts; goOn?: undefined } | { texts: SkillRunTexts; goOn: SkillGoOn });

/**
 * **One of the plugin's skills, run headless from a screen** (onboarding slices 6a, 6b): staff start it (with the
 * input `texts` asks for), follow its transcript, answer its questions and permissions as cards, stop it, or follow up
 * (a run that resumes its session: changes for the executor, a reply for the assigner; Continue, for a run that stopped).
 * The skill does the work; when a run starts and when it ends, `onChanged` refreshes the screen (the server
 * has read back what it did by then).
 */
export default function SkillRunPanel({
  slug, initial, source, texts, goOn, role, staff, readOnly = false, heading = true, blocked = "", copy, startable = true, renderNote, result, onChanged, headingLevel = "h4", testId,
}: Props) {
  const { t, i18n } = useTranslation();
  const follow = useRun(slug, initial, source);
  const { run, entries, asks, live, error, busy, start, cancel, answer, revise, goOn: carryOn, resume, resumeSubagents } = follow;
  const [asking, setAsking] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [revising, setRevising] = useState(false);
  const [note, setNote] = useState("");
  const [profile, setProfile] = useState<number | null>(null);
  const [changes, setChanges] = useState("");
  // When a run this panel watched ends, the screen reads again what it changed.
  const wasLive = useRef(live);
  useEffect(() => {
    if (wasLive.current && !live) onChanged();
    wasLive.current = live;
    // `onChanged` is a fresh closure each render; only the run's liveness matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live]);
  const placed = useMemo(() => new Set(entries.flatMap((e) => (e.kind === "tool" && e.id !== "" ? [e.id] : []))), [entries]);
  const afterTool = (toolId: string) => {
    const decided = asks.filter((a) => a.tool_use_id === toolId && a.status !== "pending");
    if (decided.length === 0) return null;
    return (
      <Box component="ul" sx={{ m: 0, mt: 0.5, paddingInlineStart: 2.5 }}>
        {decided.map((a) => <Decided key={a.id} ask={a} testId={`${testId}-asks-${a.id}`} />)}
      </Box>
    );
  };
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const why = blocked;
  // At its context limit no round starts in its session: the next one is a fresh run, with its report as the note.
  const atLimit = run !== null && !live && run.outcome === "context_limit";
  const noRoom = run !== null && !live && run.room?.state === "none";
  // How it goes on, as the server says it (JSW-177); why it stopped short in its skill's own words, when it has them.
  const way = run !== null && !live ? run.go_on : null;
  const unfinished = goOn !== undefined && run !== null && !live && !atLimit ? goOn.why(run) : null;
  const stopped = run !== null && way !== null && !(atLimit && noRoom) && (stoppedShort(run) || (unfinished !== null && way.how === "changes"));
  // A run that failed, was stopped or met the usage limit says so itself; one that finished didn't get done.
  const badge = run === null ? null
    : goOn !== undefined && unfinished !== null && run.status === "done" ? { state: "waiting" as const, label: goOn.badge } : runBadge(run, t);
  const canResume = run !== null && !live && run.outcome === "limit_stopped" && run.resumable === true;
  const twice = run?.kind === "executor" || run?.kind === "reviewer";  // it offers a fresh run beside the session's next round
  const [message, setMessage] = useGoOnDraft(run, goOn);
  // Which actions this run offers; without staff they show disabled, the hint under them saying why.
  const offers = {
    cancel: !readOnly && live && !isStopping(run),
    revise: goOn === undefined && !readOnly && run !== null && run.revisable && !noRoom && way?.how === "changes",
    start: !readOnly && !live && startable && (goOn === undefined || run === null) && !(stopped && twice && run?.revisable === true && !noRoom),
    goOn: !readOnly && stopped,
  };
  // Resume or start fresh (JSW-38): an executor's or reviewer's ended run offers both, with what each costs.
  const followup = (offers.revise || (offers.goOn && run?.revisable === true && !noRoom)) && run !== null && run.followup !== undefined ? run.followup : null;
  const fresh = (offers.revise || (noRoom && !atLimit)) && offers.start && run !== null && twice && (run.followup !== null || noRoom);
  const startFresh = (findings: string) => {
    if (run === null) return;
    // The assigner's note is its request, the whole of its task: it goes first again.
    const quoted = atLimit ? reportNote(run.id, findings) : findings.trim() === "" ? "" : freshNote(run.id, findings);
    setNote(run.kind === "assigner" && run.revises === null ? `${run.note.trim()}\n\n${quoted}`.trim() : quoted);
    setRevising(false);
    setAsking(true);
  };
  const copied = (copy?.reason ?? "") !== "";
  const off = !staff || busy || copied;
  const turn = run?.kind === "playground";  // a chat's turn goes on from the one before: its message is no change asked for
  const over = goOn !== undefined && run !== null ? goOn : null;  // its start dialog is Start over's

  return (
    <Box
      role="group"
      {...(heading ? { "aria-labelledby": `${testId}-title` } : { "aria-label": texts.title })}
      data-testid={testId}
      sx={heading ? { borderTop: 1, borderColor: "divider", pt: 1.5 } : undefined}
    >
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 0.5 }}>
        {heading && <Typography variant="subtitle2" component={headingLevel} id={`${testId}-title`}>{texts.title}</Typography>}
        {heading && badge !== null && (
          <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} />
        )}
        <Box sx={{ flexGrow: 1 }} />
        {offers.cancel && (
          <Button size="small" variant="outlined" color="error" startIcon={<StopRoundedIcon />} onClick={() => setStopping(true)} disabled={off} data-testid={`${testId}-cancel`}>
            {t("setup.runs.cancel")}
          </Button>
        )}
        {goOn === undefined && offers.revise && (
          <Button size="small" variant="outlined" startIcon={<EditNoteRoundedIcon />} onClick={() => setRevising(true)} disabled={off} data-testid={`${testId}-revise`}>
            {texts.revise}
          </Button>
        )}
        {fresh && run !== null && (
          <Box component="span" title={why || undefined}>
            <Button
              size="small"
              variant="outlined"
              startIcon={<RestartAltRoundedIcon />}
              onClick={() => startFresh(run.kind === "reviewer" ? run.marker : "")}
              disabled={off || why !== ""}
              data-testid={`${testId}-fresh`}
            >
              {t("followup.startFresh")}
            </Button>
          </Box>
        )}
        {offers.start && (
          <Box component="span" title={why || undefined}>
            <Button size="small" variant="outlined" startIcon={<PlayArrowRoundedIcon />} onClick={() => setAsking(true)} disabled={off || why !== ""} data-testid={`${testId}-run`}>
              {texts.run}
            </Button>
          </Box>
        )}
      </Stack>
      {(offers.cancel || offers.revise || offers.start || offers.goOn || (!readOnly && asks.some((a) => a.status === "pending"))) && (
        <Box sx={{ mb: 1 }}>
          <SignInHint text={t("auth.hint.run")} testId={`${testId}-sign-in-hint`} />
          <InstanceCopyHint reason={copy?.reason ?? ""} text={copy?.text} testId={`${testId}-copy-hint`} />
        </Box>
      )}
      {heading && <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{texts.intro}</Typography>}
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.runs.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {run === null ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-none`}>{texts.none}</Typography>
      ) : (
        <Stack sx={{ gap: 1 }}>
          <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-meta`}>
            {run.finished !== null
              ? t("setup.runs.finished", { when: when(run.finished) })
              : run.status === "queued" || run.status === "running" ? t(`setup.runs.live.${run.status}`) : t("setup.runs.ending")}
            {run.requested_by !== "" && ` · ${t("setup.runs.by", { who: run.requested_by })}`}
            {" · "}<RunProfileText run={run} testId={`${testId}-profile`} />
            <RunCostLine run={run} testId={`${testId}-cost`} />
          </Typography>
          <RunActivityLine run={run} testId={`${testId}-activity`} />
          <RunNotices run={run} testId={`${testId}-notice`} />
          {atLimit && (
            <RunContextLimit run={run} onStartFresh={!readOnly && startable ? startFresh : undefined} disabled={off} why={why} testId={`${testId}-context-limit`} />
          )}
          {!atLimit && noRoom && run.revisable && !readOnly && <RoomNote room={run.room} testId={`${testId}-no-room`} />}
          <RunScheduled
            run={run}
            onResumeNow={readOnly ? undefined : () => void resume(true, run.revises ?? undefined).then(onChanged)}
            disabled={off}
            testId={`${testId}-scheduled`}
          />
          <RunLimitNotice
            run={run}
            canResume={!readOnly && canResume}
            disabled={off}
            onResume={(now) => void resume(now).then(onChanged)}
            testId={`${testId}-limit`}
          />
          <UnfinishedSubagents
            run={run}
            onAsk={!readOnly && !live && run.revisable ? () => resumeSubagents().then(onChanged) : undefined}
            disabled={off}
            resumes={!readOnly && (canResume || (stopped && run.revisable))}
            testId={`${testId}-unfinished`}
          />
          {run.revises !== null && !turn && (
            <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
              <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-revises`}>{t(run.continues === true ? "setup.runs.goOn.continues" : "setup.runs.revises", { id: run.revises })}</Typography>
              {run.cache_missed === true && (
                <Box component="span" title={t("followup.cacheMissedHelp")}>
                  <StateBadge state="failed" label={t("followup.cacheMissed")} size="small" testId={`${testId}-cache-missed`} />
                </Box>
              )}
            </Stack>
          )}
          <RunAllowedTools run={run} testId={`${testId}-allowed`} />
          {run.note !== "" && (run.revises === null || turn) && renderNote !== undefined && (
            <Box data-testid={`${testId}-note`}>{renderNote(run.note, `${testId}-note-text`)}</Box>
          )}
          {run.note !== "" && ((run.revises !== null && !turn) || renderNote === undefined) && (
            <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }} data-testid={`${testId}-note`}>
              {run.revises === null ? texts.noteShown(run.note) : t(run.continues === true ? "setup.runs.goOn.said" : "setup.runs.changesShown", { note: run.note })}
            </Typography>
          )}
          {result?.(run)}
          {goOn !== undefined && !readOnly && canResume && (
            <Box><StartOverButton off={off} blocked={why} onClick={() => setAsking(true)} testId={`${testId}-start-over`} /></Box>
          )}
          {stopped && (
            <RunStopped
              run={run}
              why={unfinished ?? undefined}
              acts={offers.goOn}
              off={off}
              blocked={why}
              message={message}
              onMessage={setMessage}
              onContinue={(said) => void (way?.how === "changes" ? revise(said || GO_ON) : carryOn(said)).then(onChanged)}
              onResume={(now) => void resume(now).then(onChanged)}
              over={goOn !== undefined ? { label: t("setup.runs.goOn.startOver"), onClick: () => setAsking(true) }
                : twice && startable && run.revisable ? { label: t("followup.startFresh"), onClick: () => startFresh(run.kind === "reviewer" ? run.marker : "") } : undefined}
              testId={`${testId}-stopped`}
            />
          )}
          {!readOnly && !stopped && !noRoom && way !== null && way.how !== "start" && way.refused !== "" && (
            <Typography variant="body2" dir="auto" sx={{ color: "text.secondary" }} data-testid={`${testId}-refusal`}>{way.refused}</Typography>
          )}
          {followup !== null && <FollowupChoice runId={run.id} followup={followup} testId={`${testId}-followup`} />}
          {run.pr_url !== "" && (
            <Typography variant="body2" data-testid={`${testId}-pr`}>
              {t("setup.runs.pr")}{" "}
              <Link href={run.pr_url} target="_blank" rel="noreferrer" dir="ltr">{run.pr_url}</Link>
            </Typography>
          )}
          {run.error !== "" && unfinished === null && run.status !== "cancelled" && run.outcome !== "limit_stopped" && !atLimit && (
            <InlineAlert severity="error" title={t(run.started === null ? "setup.runs.neverStarted" : "setup.runs.failed")} testId={`${testId}-error`}>
              <span dir="auto">{run.error}</span>
            </InlineAlert>
          )}
          <RunAsks asks={asks} staff={staff && !readOnly && !copied} onAnswer={answer} placed={placed} testId={`${testId}-asks`} />
          <Box sx={{ maxHeight: 560, overflowY: "auto" }}>
            <TranscriptView
              entries={entries}
              live={live}
              label={t("setup.runs.transcript")}
              emptyText={live ? t("setup.runs.waiting") : t("setup.runs.noTranscript")}
              afterTool={afterTool}
              testId={`${testId}-transcript`}
            />
          </Box>
        </Stack>
      )}
      <FormDialog
        open={asking}
        onClose={() => setAsking(false)}
        onSubmit={() => {
          setAsking(false);
          void start(note, profile).then(onChanged);
          setNote("");
          setProfile(null);
        }}
        title={over !== null ? over.overTitle : texts.confirmTitle}
        submitLabel={over !== null ? t("setup.runs.goOn.startOver") : texts.confirmButton}
        cancelLabel={t("register.cancel")}
        submitDisabled={texts.inputRequired && note.trim() === ""}
        testId={`${testId}-confirm`}
      >
        {over !== null && <InlineAlert severity="warning" testId={`${testId}-over-warning`}>{over.overWarning}</InlineAlert>}
        <Typography variant="body2" sx={{ mb: 2 }}>{texts.confirm}</Typography>
        <TextInputField
          label={texts.inputLabel}
          helperText={texts.inputHelp}
          value={note}
          onChange={setNote}
          multiline
          rows={texts.inputRequired ? 5 : undefined}
          dir="auto"
          testId={`${testId}-note-input`}
        />
        <Box sx={{ mt: 2 }}>
          <RunProfileField slug={slug} role={role} value={profile} onChange={setProfile} testId={`${testId}-profile-input`} />
        </Box>
      </FormDialog>
      {goOn === undefined && <FormDialog
        open={revising}
        onClose={() => setRevising(false)}
        onSubmit={() => {
          setRevising(false);
          // The issue view lists its runs: it reads again, so the revision gets its own row.
          void revise(changes.trim()).then(onChanged);
          setChanges("");
        }}
        title={texts.reviseTitle}
        submitLabel={texts.reviseButton}
        cancelLabel={t("register.cancel")}
        submitDisabled={changes.trim() === ""}
        testId={`${testId}-revise-confirm`}
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{texts.reviseIntro}</Typography>
        <Box sx={{ mb: 2, "&:empty": { display: "none" } }}><RoomNote room={run?.room} testId={`${testId}-little-room`} /></Box>
        <TextInputField label={texts.changesLabel} value={changes} onChange={setChanges} multiline rows={4} dir="auto" testId={`${testId}-changes-input`} />
        {fresh && (
          <Box sx={{ mt: 2 }}>
            <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("followup.freshInstead")}</Typography>
            <Button
              size="small"
              variant="outlined"
              startIcon={<RestartAltRoundedIcon />}
              onClick={() => {
                startFresh(changes);
                setChanges("");
              }}
              data-testid={`${testId}-fresh-instead`}
            >
              {t("followup.startFreshWith")}
            </Button>
          </Box>
        )}
      </FormDialog>}
      <ConfirmDialog
        open={stopping}
        onClose={() => setStopping(false)}
        onConfirm={() => {
          setStopping(false);
          void cancel();
        }}
        title={t("setup.runs.cancelTitle")}
        message={texts.cancelConfirm}
        confirmLabel={t("setup.runs.cancel")}
        cancelLabel={t("register.cancel")}
        testId={`${testId}-cancel-confirm`}
      />
    </Box>
  );
}
