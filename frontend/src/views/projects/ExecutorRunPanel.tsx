import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import EditNoteRoundedIcon from "@mui/icons-material/EditNoteRounded";
import PlayArrowRoundedIcon from "@mui/icons-material/PlayArrowRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import { getInstanceRuns, requestExecutorRun, type SetupRun } from "../../api/setup";
import type { Instance } from "../../api/types";
import { ConfirmDialog, FormDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge, type StateBadgeState } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import TranscriptView from "../shared/TranscriptView";
import RunAsks, { Decided } from "./AskCards";
import { useRun } from "./useSetupRun";

const RUN_STATE: Record<SetupRun["status"], StateBadgeState> = {
  queued: "waiting", running: "running", done: "done", failed: "failed", cancelled: "cancelled",
};

type Props = { slug: string; instance: Instance; staff: boolean; onChanged: () => void; testId: string };

/**
 * **The executor, run in an issue's worktree** (onboarding slice 6a): staff run `/jira-sdlc:jira-task-executor` here
 * (with an optional note, the skill's arguments), follow its transcript, answer its questions and permissions as cards,
 * stop it, or ask for changes (a run that resumes its session). The skill does the work (the instance, the commits,
 * the PR, the issue's status); when it starts and when it ends, `onChanged` refreshes the tab (the server has read
 * back what it did by then).
 */
export default function ExecutorRunPanel({ slug, instance, staff, onChanged, testId }: Props) {
  const { t, i18n } = useTranslation();
  const follow = useRun(slug, instance.last_run, {
    start: (note) => requestExecutorRun(slug, instance.id, note),
    latest: () => getInstanceRuns(slug, instance.id).then((runs) => runs.latest),
  });
  const { run, entries, asks, live, error, busy, start, cancel, answer, revise } = follow;
  const [asking, setAsking] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [revising, setRevising] = useState(false);
  const [note, setNote] = useState("");
  const [changes, setChanges] = useState("");
  // When a run this panel watched ends, the tab reads the instance again (its state, URLs, the issue's status).
  const wasLive = useRef(live);
  useEffect(() => {
    if (wasLive.current && !live) onChanged();
    wasLive.current = live;
    // `onChanged` is a fresh closure each render; only the run's liveness matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live]);
  const waiting = run !== null && run.status === "running" && run.waiting > 0;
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
  // The server refuses the rest with its reason (another run live in this worktree, the worktree gone).
  const why = instance.state === "stale" ? t("instances.run.stale") : "";

  return (
    <Box role="group" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ borderTop: 1, borderColor: "divider", pt: 1.5 }}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap", mb: 0.5 }}>
        <Typography variant="subtitle2" component="h4" id={`${testId}-title`}>{t("instances.run.title")}</Typography>
        {run !== null && (
          <StateBadge
            state={waiting ? "waiting" : RUN_STATE[run.status]}
            label={waiting ? t("setup.runs.waitingForYou") : t(`setup.runs.status.${run.status}`)}
            size="small"
            testId={`${testId}-status`}
          />
        )}
        <Box sx={{ flexGrow: 1 }} />
        {staff && live && (
          <Button size="small" variant="outlined" color="error" startIcon={<StopRoundedIcon />} onClick={() => setStopping(true)} disabled={busy} data-testid={`${testId}-cancel`}>
            {t("setup.runs.cancel")}
          </Button>
        )}
        {staff && !live && run !== null && run.revisable && (
          <Button size="small" variant="outlined" startIcon={<EditNoteRoundedIcon />} onClick={() => setRevising(true)} disabled={busy} data-testid={`${testId}-revise`}>
            {t("setup.runs.revise")}
          </Button>
        )}
        {staff && !live && (
          <Box component="span" title={why || undefined}>
            <Button size="small" variant="outlined" startIcon={<PlayArrowRoundedIcon />} onClick={() => setAsking(true)} disabled={busy || why !== ""} data-testid={`${testId}-run`}>
              {t("instances.run.run")}
            </Button>
          </Box>
        )}
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>{t("instances.run.intro")}</Typography>
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.runs.refused")} testId={`${testId}-refused`}>
          <span dir="auto">{error}</span>
        </InlineAlert>
      )}
      {run === null ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-none`}>{t("instances.run.none")}</Typography>
      ) : (
        <Stack sx={{ gap: 1 }}>
          <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-meta`}>
            {run.finished !== null
              ? t("setup.runs.finished", { when: when(run.finished) })
              : run.status === "queued" || run.status === "running" ? t(`setup.runs.live.${run.status}`) : t("setup.runs.ending")}
            {run.requested_by !== "" && ` · ${t("setup.runs.by", { who: run.requested_by })}`}
            {run.cost_usd !== null && ` · ${new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(run.cost_usd)}`}
          </Typography>
          {run.revises !== null && (
            <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-revises`}>{t("setup.runs.revises", { id: run.revises })}</Typography>
          )}
          {run.note !== "" && (
            <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }} data-testid={`${testId}-note`}>
              {t(run.revises !== null ? "setup.runs.changesShown" : "setup.runs.noteShown", { note: run.note })}
            </Typography>
          )}
          {run.pr_url !== "" && (
            <Typography variant="body2" data-testid={`${testId}-pr`}>
              {t("setup.runs.pr")}{" "}
              <Link href={run.pr_url} target="_blank" rel="noreferrer" dir="ltr">{run.pr_url}</Link>
            </Typography>
          )}
          {run.error !== "" && run.status !== "cancelled" && (
            <InlineAlert severity="error" title={t("setup.runs.failed")} testId={`${testId}-error`}>
              <span dir="auto">{run.error}</span>
            </InlineAlert>
          )}
          <RunAsks asks={asks} staff={staff} onAnswer={answer} placed={placed} testId={`${testId}-asks`} />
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
          void start(note).then(onChanged);
          setNote("");
        }}
        title={t("instances.run.confirmTitle", { key: instance.issue_key })}
        submitLabel={t("instances.run.confirmButton")}
        cancelLabel={t("register.cancel")}
        testId={`${testId}-confirm`}
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{t("instances.run.confirm", { n: instance.n })}</Typography>
        <TextInputField label={t("setup.runs.note")} helperText={t("instances.run.noteHelp")} value={note} onChange={setNote} multiline dir="auto" testId={`${testId}-note-input`} />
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
        testId={`${testId}-revise-confirm`}
      >
        <Typography variant="body2" sx={{ mb: 2 }}>{t("instances.run.reviseIntro")}</Typography>
        <TextInputField label={t("setup.runs.changes")} value={changes} onChange={setChanges} multiline rows={4} dir="auto" testId={`${testId}-changes-input`} />
      </FormDialog>
      <ConfirmDialog
        open={stopping}
        onClose={() => setStopping(false)}
        onConfirm={() => {
          setStopping(false);
          void cancel();
        }}
        title={t("setup.runs.cancelTitle")}
        message={t("instances.run.cancelConfirm")}
        confirmLabel={t("setup.runs.cancel")}
        cancelLabel={t("register.cancel")}
        testId={`${testId}-cancel-confirm`}
      />
    </Box>
  );
}
