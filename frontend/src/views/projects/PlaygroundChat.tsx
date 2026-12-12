import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import SendRoundedIcon from "@mui/icons-material/SendRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import { refusalText } from "../../api/client";
import { isActivity, type AppEvent } from "../../api/events";
import { getRunStream, type RunEntry } from "../../api/setup";
import type { ChatTurn, PlaygroundChat as Chat } from "../../api/types";
import { getPlaygroundChat, sayToPlayground } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { TextInputField } from "../../design-system/components/forms";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import SignInHint from "../shared/SignInHint";
import TranscriptView from "../shared/TranscriptView";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";
import RunAsks, { Decided } from "./AskCards";
import { RunActivityLine, RunLimitNotice } from "./RunActivity";
import { runBadge } from "./runActivityState";
import { isLive, useRun } from "./useSetupRun";

type Props = {
  slug: string;
  instanceId: number;
  /** A staff user is signed in: without one the composer and the cards show disabled, with a sign-in hint. */
  staff: boolean;
  /** The playground's worktree is gone, or it was converted to an issue: the chat is read, never sent to. */
  readOnly?: boolean;
  /** A turn ended: what the worktree holds may have changed (its commits). */
  onTurnEnded?: () => void;
  headingLevel?: "h2" | "h3";
  testId: string;
};

/** An event that may change the chat: a turn of it or the run holding its worktree (`held_by`), or a new playground
 * turn or Convert to issue queued in its project (another tab, `jsw playground say`; a convert holds the worktree, so
 * the chat takes no message while it runs). Never a run's activity, which the live turn patches in itself. */
const aboutChat = (slug: string, runs: ReadonlySet<number>) => (event: AppEvent) =>
  !isActivity(event) && event.subject_type === "Run" &&
  (runs.has(event.subject_id) || (event.project_slug === slug && (event.payload.kind === "playground" || event.payload.kind === "convert")));

/**
 * **A playground's chat** (JSW-124): its live session, a turn per message. Each message is a run in the playground's
 * worktree (kind `playground`), the first starting a Claude session and every later one resuming it, so the turns read
 * as one conversation: each earlier turn its message and its reply (its whole transcript on request), the latest one
 * followed live (its transcript, its question and permission cards, Stop). The composer sends the next message once
 * the turn before has ended; the server says why it can't (`refusal`). The lead sends the same through `jsw playground
 * say`, and its turns show here as they are queued.
 */
export default function PlaygroundChat({ slug, instanceId, staff, readOnly = false, onTurnEnded, headingLevel = "h2", testId }: Props) {
  const { t } = useTranslation();
  const { direction } = useTheme();  // the send arrow points the way the text runs
  const [chat, setChat] = useState<{ id: number; data: Chat } | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const shown = chat?.id === instanceId ? chat.data : null;
  const load = () =>
    getPlaygroundChat(instanceId).then((data) => { setChat({ id: instanceId, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  useEffect(() => {
    void getPlaygroundChat(instanceId).then((data) => { setChat({ id: instanceId, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  }, [instanceId]);
  const runIds = useMemo(() => new Set([...(shown?.turns ?? []).map((turn) => turn.id), ...(shown?.held_by != null ? [shown.held_by] : [])]), [shown]);
  useEventRefresh(aboutChat(slug, runIds), () => void load(), { active: shown?.live != null || shown?.held_by != null, fallbackMs: LIVE_POLL_MS });

  if (shown === null) {
    if (error === undefined) return <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.chat.loading")}</LoadingLine>;
    return <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.chat.loadError")}</InlineAlert>;
  }
  const turns = shown.turns;
  const latest = turns.length > 0 ? turns[turns.length - 1] : null;
  const earlier = turns.slice(0, -1);
  const closed = readOnly || shown.playground.kind !== "playground";
  const send = () => {
    const message = draft.trim();
    if (message === "") return;
    setSending(true);
    setRefused(null);
    sayToPlayground(instanceId, message).then(
      () => { setDraft(""); void load(); },
      (cause: unknown) => setRefused(refusalText(cause)),
    ).finally(() => setSending(false));
  };
  const Heading = headingLevel;

  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ display: "flex", flexDirection: "column", gap: 1.5, minWidth: 0 }}>
      <Box>
        <Typography variant="h6" component={Heading} id={`${testId}-title`}>{t("playgrounds.chat.title")}</Typography>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t(closed ? "playgrounds.chat.introKept" : "playgrounds.chat.intro")}</Typography>
      </Box>
      {shown.count > turns.length && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-older`}>{t("playgrounds.chat.older", { count: shown.count - turns.length })}</Typography>
      )}
      {turns.length === 0 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>{t(closed ? "playgrounds.chat.emptyKept" : "playgrounds.chat.empty")}</Typography>
      ) : (
        <Box component="ol" aria-label={t("playgrounds.chat.turns")} sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexDirection: "column", gap: 2 }}>
          {earlier.map((turn) => (
            <Box component="li" key={turn.id}><EarlierTurn slug={slug} turn={turn} testId={`${testId}-turn-${turn.id}`} /></Box>
          ))}
          {latest !== null && (
            <Box component="li" key={latest.id}>
              <LatestTurn
                key={latest.id}
                slug={slug}
                instanceId={instanceId}
                turn={latest}
                staff={staff && !closed}
                onEnded={() => { void load(); onTurnEnded?.(); }}
                testId={`${testId}-turn-${latest.id}`}
              />
            </Box>
          )}
        </Box>
      )}
      {!closed && (
        <Box component="form" onSubmit={(e) => { e.preventDefault(); send(); }} sx={{ display: "flex", flexDirection: "column", gap: 1 }} data-testid={`${testId}-composer`}>
          <TextInputField
            label={t("playgrounds.chat.message")}
            helperText={shown.refusal !== "" ? shown.refusal : t("playgrounds.chat.messageHelp")}
            value={draft}
            onChange={setDraft}
            multiline
            rows={3}
            dir="auto"
            disabled={!staff}
            testId={`${testId}-message`}
          />
          <Stack direction="row" sx={{ gap: 1, alignItems: "center" }}>
            <Button
              type="submit"
              variant="contained"
              startIcon={<SendRoundedIcon style={direction === "rtl" ? { transform: "scaleX(-1)" } : undefined} />}
              disabled={!staff || sending || draft.trim() === "" || shown.refusal !== ""}
              data-testid={`${testId}-send`}
            >
              {t("playgrounds.chat.send")}
            </Button>
            <SignInHint text={t("auth.hint.run")} testId={`${testId}-sign-in-hint`} />
          </Stack>
          {refused !== null && (
            <InlineAlert severity="error" title={t("playgrounds.chat.refused")} testId={`${testId}-refused`}><span dir="auto">{refused}</span></InlineAlert>
          )}
        </Box>
      )}
    </Box>
  );
}

/** The message a turn was sent, as the person (or the lead) wrote it. */
function Message({ turn, testId }: { turn: ChatTurn; testId: string }) {
  const { t, i18n } = useTranslation();
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(turn.created));
  return (
    <Box sx={{ bgcolor: "background.sunken", borderRadius: 1, px: 1.5, py: 1 }} data-testid={`${testId}-message`}>
      <Typography variant="caption" sx={{ color: "text.secondary" }}>{t("playgrounds.chat.from", { who: turn.requested_by || t("playgrounds.chat.someone"), when })}</Typography>
      <Typography variant="body2" dir="auto" sx={{ whiteSpace: "pre-wrap" }}>{turn.message}</Typography>
    </Box>
  );
}

/** Why a turn ended without its reply: its error, unless it was stopped (its badge says so) or stopped on the limit. */
function TurnError({ turn, testId }: { turn: ChatTurn; testId: string }) {
  const { t } = useTranslation();
  if (turn.error === "" || turn.status === "cancelled" || turn.outcome === "limit_stopped") return null;
  return <InlineAlert severity="error" title={t("setup.runs.failed")} testId={`${testId}-error`}><span dir="auto">{turn.error}</span></InlineAlert>;
}

/** An earlier turn: its message, its reply, and its whole transcript when asked for (read once, from its stream). */
function EarlierTurn({ slug, turn, testId }: { slug: string; turn: ChatTurn; testId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [entries, setEntries] = useState<RunEntry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const toggle = () => {
    setOpen(!open);
    if (!open && entries === null) {
      getRunStream(slug, turn.id, 0).then((stream) => setEntries(stream.entries), () => setFailed(true));
    }
  };
  const badge = runBadge(turn, t);
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      <Message turn={turn} testId={testId} />
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        {turn.status !== "done" && <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} />}
        <Button size="small" onClick={toggle} aria-expanded={open} data-testid={`${testId}-toggle`}>
          {t(open ? "playgrounds.chat.hideTurn" : "playgrounds.chat.showTurn")}
        </Button>
      </Stack>
      <TurnError turn={turn} testId={testId} />
      {open ? (
        failed ? <InlineAlert severity="error" testId={`${testId}-transcript-error`}>{t("playgrounds.chat.transcriptError")}</InlineAlert>
          : entries === null ? <LoadingLine testId={`${testId}-transcript-loading`}>{t("playgrounds.chat.transcriptLoading")}</LoadingLine>
            : <TranscriptView entries={entries} label={t("setup.runs.transcript")} emptyText={t("setup.runs.noTranscript")} testId={`${testId}-transcript`} />
      ) : turn.reply !== "" && (
        <Box data-testid={`${testId}-reply`}><MarkdownText markdown={turn.reply} headingOffset={3} dense testId={`${testId}-reply-text`} /></Box>
      )}
    </Stack>
  );
}

/** The latest turn, followed live (`useRun`): its transcript as it comes, its cards, Stop while it works. */
function LatestTurn({ slug, instanceId, turn, staff, onEnded, testId }: {
  slug: string; instanceId: number; turn: ChatTurn; staff: boolean; onEnded: () => void; testId: string;
}) {
  const { t } = useTranslation();
  const follow = useRun(slug, turn, { start: (note) => sayToPlayground(instanceId, note) });
  const { run, entries, asks, live, error, busy, cancel, answer, resume } = follow;
  const [stopping, setStopping] = useState(false);
  const wasLive = useRef(isLive(turn));
  useEffect(() => {
    if (wasLive.current && !live) onEnded();
    wasLive.current = live;
    // `onEnded` is a fresh closure each render; only the turn's liveness matters.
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
  const current: ChatTurn = run === null ? turn : { ...turn, ...run };
  const badge = runBadge(current, t);
  return (
    <Stack sx={{ gap: 1 }} data-testid={testId}>
      <Message turn={current} testId={testId} />
      <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
        <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} />
        <Box sx={{ flexGrow: 1 }} />
        {live && (
          <Button size="small" variant="outlined" color="error" startIcon={<StopRoundedIcon />} onClick={() => setStopping(true)} disabled={!staff || busy} data-testid={`${testId}-cancel`}>
            {t("playgrounds.chat.stop")}
          </Button>
        )}
      </Stack>
      <RunActivityLine run={current} testId={`${testId}-activity`} />
      <RunLimitNotice run={current} canResume={staff && !live && current.resumable === true} disabled={!staff || busy} onResume={(now) => void resume(now).then(onEnded)} testId={`${testId}-limit`} />
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.runs.refused")} testId={`${testId}-refused`}><span dir="auto">{error}</span></InlineAlert>
      )}
      <TurnError turn={current} testId={testId} />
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
      <ConfirmDialog
        open={stopping}
        onClose={() => setStopping(false)}
        onConfirm={() => { setStopping(false); void cancel(); }}
        title={t("playgrounds.chat.stopTitle")}
        message={t("playgrounds.chat.stopConfirm")}
        confirmLabel={t("playgrounds.chat.stop")}
        cancelLabel={t("register.cancel")}
        testId={`${testId}-cancel-confirm`}
      />
    </Stack>
  );
}
