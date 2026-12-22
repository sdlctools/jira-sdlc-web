import { useEffect, useMemo, useRef, useState, type ClipboardEvent, type DragEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import AddPhotoAlternateRoundedIcon from "@mui/icons-material/AddPhotoAlternateRounded";
import AutoAwesomeRoundedIcon from "@mui/icons-material/AutoAwesomeRounded";
import PersonRoundedIcon from "@mui/icons-material/PersonRounded";
import SendRoundedIcon from "@mui/icons-material/SendRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import { refusalText } from "../../api/client";
import { isActivity, type AppEvent } from "../../api/events";
import { getRunStream, type RunEntry } from "../../api/setup";
import type { ChatResume, ChatTurn, PlaygroundChat as Chat } from "../../api/types";
import { getPlaygroundChat, sayToPlayground } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { DurationText, InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { FileInputButton, SelectField, TextInputField } from "../../design-system/components/forms";
import { compactNumber } from "../../lib/workspace/format";
import { withPage } from "../../lib/extension";
import { ClampedContent } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import SignInHint from "../shared/SignInHint";
import TranscriptView from "../shared/TranscriptView";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { useEventRefresh } from "../shared/useEventRefresh";
import RunAsks, { Decided } from "./AskCards";
import { PendingAttachments, TurnPictures } from "./ChatPictures";
import { ElementTile, PageActions, PageAddress, PageStatus } from "./PageToolsParts";
import { pastedPictures, PICTURE_MAX_MB, PICTURE_TYPES, PICTURES_MAX, usePendingPictures } from "./chatPictures";
import { RunActivityLine, RunLimitNotice } from "./RunActivity";
import { runBadge } from "./runActivityState";
import { isLive, useRun } from "./useSetupRun";
import type { PageTools } from "./usePageTools";
import { ID_MARK, sessionStarts, shortSession, TURN_CLAMP } from "./playgroundChatState";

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
  /** In the Chrome extension's side panel (`PlaygroundPanelMain`): no introduction, and it opens at its latest turn. */
  panel?: boolean;
  /** What the extension adds there: the page beside the chat, and choosing in it. */
  tools?: PageTools | null;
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
 * say`, and its turns show here as they are queued. Pictures (backlog 917) are pasted, dropped on the composer or
 * picked, shown there with a Remove each, and sent with the message in one request, so a refusal leaves both in place;
 * a paste with text in it stays a text paste. In the Chrome extension's side panel (`tools`) the page's address, an
 * element picked in it and pictures of it go too, the first two as words after the message (`withPage`).
 */
export default function PlaygroundChat({ slug, instanceId, staff, readOnly = false, onTurnEnded, headingLevel = "h2", panel = false, tools = null, testId }: Props) {
  const { t, i18n } = useTranslation();
  const { direction } = useTheme();  // the send arrow points the way the text runs
  const [chat, setChat] = useState<{ id: number; data: Chat } | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  // The next message's session (backlog 688): resume the last one (the default, when there is one) or start anew.
  const [fresh, setFresh] = useState(false);
  const { pictures, refused: picturesRefused, add: addPictures, remove: removePictures } = usePendingPictures();
  const [dropping, setDropping] = useState(false);
  const shown = chat?.id === instanceId ? chat.data : null;
  const load = () =>
    getPlaygroundChat(instanceId).then((data) => { setChat({ id: instanceId, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  useEffect(() => {
    void getPlaygroundChat(instanceId).then((data) => { setChat({ id: instanceId, data }); setError(undefined); }, (cause: unknown) => setError(cause));
  }, [instanceId]);
  const runIds = useMemo(() => new Set([...(shown?.turns ?? []).map((turn) => turn.id), ...(shown?.held_by != null ? [shown.held_by] : [])]), [shown]);
  useEventRefresh(aboutChat(slug, runIds), () => void load(), { active: shown?.live != null || shown?.held_by != null, fallbackMs: LIVE_POLL_MS });

  // A picture taken in the page is the composer's as any other: through the latest `addPictures`, which counts them.
  const takePicture = useRef(addPictures);
  useEffect(() => { takePicture.current = addPictures; });
  const onPicture = tools?.onPicture;
  useEffect(() => onPicture?.((file) => takePicture.current([file])), [onPicture]);
  const end = useRef<HTMLDivElement>(null);
  // Again once the extension's part has joined the composer, which it makes taller.
  const drawn = shown === null ? "" : tools === null ? "chat" : "chat and tools";
  useEffect(() => { if (panel && drawn !== "") end.current?.scrollIntoView?.({ block: "end" }); }, [panel, drawn, instanceId]);

  if (shown === null) {
    if (error === undefined) return <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.chat.loading")}</LoadingLine>;
    return <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.chat.loadError")}</InlineAlert>;
  }
  const turns = shown.turns;
  const starts = sessionStarts(turns);
  const latest = turns.length > 0 ? turns[turns.length - 1] : null;
  const closed = readOnly || shown.playground.kind !== "playground";
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const send = () => {
    const message = draft.trim();
    if (message === "" && pictures.length === 0) return;
    setSending(true);
    setRefused(null);
    const resumable = shown.session_id !== null;
    sayToPlayground(instanceId, tools === null ? message : withPage(message, tools), resumable && fresh, pictures.map((p) => p.file)).then(
      () => { setDraft(""); removePictures(pictures); tools?.sent(); setFresh(false); void load(); },
      (cause: unknown) => setRefused(refusalText(cause)),
    ).finally(() => setSending(false));
  };
  const paste = (e: ClipboardEvent) => {
    const found = staff ? pastedPictures(e.clipboardData) : [];
    if (found.length === 0) return;
    e.preventDefault();
    addPictures(found);
  };
  // Files only: dragged text still drops into the message. A file is always taken here, or the browser would open it.
  const dragOver = (e: DragEvent) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    setDropping(staff);
  };
  const drop = (e: DragEvent) => {
    setDropping(false);
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    if (staff) addPictures([...e.dataTransfer.files]);
  };
  const messageId = `${testId}-message-box`;
  const Heading = headingLevel;

  return (
    <Box component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
      <Box>
        <Typography variant="h6" component={Heading} id={`${testId}-title`}>{t("playgrounds.chat.title")}</Typography>
        {!panel && <Typography variant="body2" sx={{ color: "text.secondary" }}>{t(closed ? "playgrounds.chat.introKept" : "playgrounds.chat.intro")}</Typography>}
      </Box>
      {shown.count > turns.length && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-older`}>{t("playgrounds.chat.older", { count: shown.count - turns.length })}</Typography>
      )}
      {turns.length === 0 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>{t(closed ? "playgrounds.chat.emptyKept" : "playgrounds.chat.empty")}</Typography>
      ) : (
        <Box component="ol" aria-label={t("playgrounds.chat.turns")} sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexDirection: "column", gap: 2 }}>
          {turns.map((turn) => {
            const id = `${testId}-turn-${turn.id}`;
            return (
              <Box component="li" key={turn.id} sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                {starts.has(turn.id) && <SessionDivider turn={turn} when={when} testId={`${id}-session`} />}
                {turn === latest ? (
                  <LatestTurn
                    key={turn.id}
                    slug={slug}
                    instanceId={instanceId}
                    turn={turn}
                    staff={staff && !closed}
                    when={when}
                    onEnded={() => { void load(); onTurnEnded?.(); }}
                    testId={id}
                  />
                ) : <EarlierTurn slug={slug} turn={turn} when={when} testId={id} />}
              </Box>
            );
          })}
        </Box>
      )}
      {!closed && (
        // Sticky at the bottom of the page's scroll while the chat is in view: the next message is always at hand.
        <Paper
          component="form"
          variant="outlined"
          onSubmit={(e) => { e.preventDefault(); send(); }}
          onPaste={paste}
          onDragOver={dragOver}
          onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropping(false); }}
          onDrop={drop}
          sx={{
            position: "sticky", bottom: 0, zIndex: 2, p: 1.5, borderRadius: 2, boxShadow: 4, display: "flex", flexDirection: "column", gap: 1,
            ...(dropping ? { borderColor: "primary.main", bgcolor: "action.hover" } : {}),
          }}
          data-testid={`${testId}-composer`}
        >
          {tools !== null && <PageAddress tools={tools} onRemoved={() => document.getElementById(messageId)?.focus()} testId={`${testId}-page-address`} />}
          <TextInputField
            label={t("playgrounds.chat.message")}
            helperText={shown.refusal !== "" ? shown.refusal : undefined}
            placeholder={t("playgrounds.chat.messageHelp")}
            value={draft}
            onChange={setDraft}
            multiline
            rows={2}
            dir="auto"
            disabled={!staff}
            id={messageId}
            testId={`${testId}-message`}
          />
          <PendingAttachments
            first={tools === null || tools.element === null ? null : {
              id: "element",
              tile: <ElementTile element={tools.element} testId={`${testId}-page-element`} />,
              remove: t("playgrounds.chat.page.removeElement"),
              onRemove: tools.removeElement,
              testId: `${testId}-page-element-remove`,
            }}
            pictures={pictures}
            onRemove={(picture) => removePictures([picture])}
            onEmptied={() => document.getElementById(messageId)?.focus()}
            testId={`${testId}-pictures`}
          />
          {picturesRefused.length > 0 && (
            <InlineAlert severity="warning" testId={`${testId}-pictures-refused`}>
              {picturesRefused.map(({ why, name }, i) => (
                <Box component="span" key={i} dir="auto" sx={{ display: "block" }}>{t(`playgrounds.chat.pictures.${why}`, { name, mb: PICTURE_MAX_MB, max: PICTURES_MAX })}</Box>
              ))}
            </InlineAlert>
          )}
          {tools !== null && <PageStatus tools={tools} testId={`${testId}-page-actions`} />}
          <Stack direction="row" sx={{ gap: 1, alignItems: "center", flexWrap: "wrap" }}>
            {tools !== null && <PageActions tools={tools} disabled={!staff} testId={`${testId}-page-actions`} />}
            <FileInputButton
              label={t("playgrounds.chat.pictures.add")}
              accept={PICTURE_TYPES}
              onFiles={addPictures}
              multiple
              variant="outlined"
              size="small"
              startIcon={<AddPhotoAlternateRoundedIcon fontSize="small" />}
              iconOnly={tools !== null}
              disabled={!staff}
              testId={`${testId}-add-pictures`}
            />
            <SignInHint text={t("auth.hint.run")} testId={`${testId}-sign-in-hint`} />
            <Box sx={{ flexGrow: 1 }} />
            {shown.session_id === null ? (
              <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-next-session`}>{t("playgrounds.chat.startsNew")}</Typography>
            ) : (
              // Resume the last session (its turns and context, to choose by) or start a new one (backlog 688).
              <Box sx={{ minWidth: 0, maxWidth: 420, flex: "0 1 auto" }}>
                <SelectField
                  label={t("playgrounds.chat.sessionChoice")}
                  value={fresh ? "new" : "resume"}
                  onChange={(v) => setFresh(v === "new")}
                  options={[
                    { value: "resume", label: <ResumeLabel id={shown.session_id} resume={shown.resume ?? null} /> },
                    { value: "new", label: t("playgrounds.chat.newSession") },
                  ]}
                  disabled={!staff}
                  testId={`${testId}-session-choice`}
                />
              </Box>
            )}
            <Button
              type="submit"
              variant="contained"
              startIcon={<SendRoundedIcon style={direction === "rtl" ? { transform: "scaleX(-1)" } : undefined} />}
              disabled={!staff || sending || (draft.trim() === "" && pictures.length === 0) || shown.refusal !== ""}
              data-testid={`${testId}-send`}
            >
              {t("playgrounds.chat.send")}
            </Button>
          </Stack>
          {refused !== null && (
            <InlineAlert severity="error" title={t("playgrounds.chat.refused")} testId={`${testId}-refused`}><span dir="auto">{refused}</span></InlineAlert>
          )}
        </Paper>
      )}
      <Box ref={end} aria-hidden />
    </Box>
  );
}

/** A sentence with a session's short id in it (at `ID_MARK`), the id left to right, the whole id on hover. */
function SessionText({ text, id }: { text: string; id: string }) {
  const [before, after = ""] = text.split(ID_MARK);
  return (
    <>
      {before}
      <Box component="span" dir="ltr" title={id} sx={{ fontFamily: "monospace" }}>{shortSession(id)}</Box>
      {after}
    </>
  );
}

/** The resume choice's words: the session's short id, how many turns it has had, and its last context against the
 * model's window when measured. */
function ResumeLabel({ id, resume }: { id: string; resume: ChatResume | null }) {
  const { t, i18n } = useTranslation();
  const n = (v: number) => compactNumber(v, i18n.language);
  const details = [
    ...(resume === null ? [] : [t("playgrounds.chat.turnsCount", { count: resume.turns })]),
    ...(resume?.context == null ? [] : [resume.window == null ? t("playgrounds.chat.contextOnly", { context: n(resume.context) })
      : t("playgrounds.chat.contextOf", { context: n(resume.context), window: n(resume.window) })]),
  ];
  const more = details.length > 0 ? ` (${details.join(" · ")})` : "";
  return (
    // Where it is cut (a narrow panel), the whole of it on hover.
    <span title={`${t("playgrounds.chat.resumeSession", { id: shortSession(id) })}${more}`}>
      <SessionText text={t("playgrounds.chat.resumeSession", { id: ID_MARK })} id={id} />
      {more !== "" && <Box component="span" sx={{ color: "text.secondary" }}>{more}</Box>}
    </span>
  );
}

/** Where a turn starts a session the turn before didn't run in: its short id and when it started. */
function SessionDivider({ turn, when, testId }: { turn: ChatTurn; when: (v: string) => string; testId: string }) {
  const { t } = useTranslation();
  return (
    <Stack direction="row" sx={{ alignItems: "center", gap: 1.5 }} data-testid={testId}>
      <Box sx={{ flex: 1, borderTop: 1, borderColor: "divider" }} />
      <Typography variant="caption" sx={{ color: "text.secondary", textAlign: "center" }}>
        <SessionText text={t("playgrounds.chat.session", { id: ID_MARK, when: when(turn.started ?? turn.created) })} id={turn.session_id} />
      </Typography>
      <Box sx={{ flex: 1, borderTop: 1, borderColor: "divider" }} />
    </Stack>
  );
}

/** A turn's card: who sent it and when, its figures (how long, its own cost, its session) and its state, then what it holds. */
function TurnCard({ turn, when, actions, children, testId }: {
  turn: ChatTurn; when: (v: string) => string; actions?: ReactNode; children: ReactNode; testId: string;
}) {
  const { t, i18n } = useTranslation();
  const badge = runBadge(turn, t);
  const usd = (v: number) => new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(v);
  // A turn resumes the session: its own share is what it cost (JSW-38); the first turn's is its whole cost.
  const own = turn.revises === null ? turn.cost_usd : (turn.own_cost_usd ?? null);
  const who = turn.requested_by || t("playgrounds.chat.someone");
  return (
    <Paper variant="outlined" sx={{ borderRadius: 2, p: { xs: 1.5, sm: 2 }, display: "flex", flexDirection: "column", gap: 1.25, minWidth: 0 }} data-testid={testId}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 1, flexWrap: "wrap", rowGap: 0.5 }}>
        <Avatar sx={{ width: 26, height: 26, bgcolor: "action.selected", color: "text.secondary" }}><PersonRoundedIcon sx={{ fontSize: 18 }} /></Avatar>
        <Typography variant="subtitle2" component="span" dir="auto" sx={{ minWidth: 0, overflowWrap: "anywhere" }}>{who}</Typography>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>{when(turn.created)}</Typography>
        <Box sx={{ flexGrow: 1 }} />
        <Stack direction="row" component="span" sx={{ alignItems: "center", gap: 1, color: "text.secondary", "& time": { typography: "caption" } }} data-testid={`${testId}-figures`}>
          {turn.started !== null && (
            <DurationText start={Date.parse(turn.started)} end={turn.finished === null ? (isLive(turn) ? null : Date.parse(turn.started)) : Date.parse(turn.finished)} testId={`${testId}-duration`} />
          )}
          {own !== null && (
            <Typography variant="caption" component="span" dir="ltr" title={turn.revises === null ? undefined : t("playgrounds.chat.ownCost", { session: usd(turn.session_cost_usd ?? turn.cost_usd ?? own) })} data-testid={`${testId}-cost`}>
              {usd(own)}
            </Typography>
          )}
          {turn.session_id !== "" && (
            <Typography variant="caption" component="span" dir="ltr" title={t("playgrounds.chat.sessionFull", { id: turn.session_id })} sx={{ fontFamily: "monospace" }} data-testid={`${testId}-session-id`}>
              {shortSession(turn.session_id)}
            </Typography>
          )}
        </Stack>
        <StateBadge state={badge.state} label={badge.label} size="small" testId={`${testId}-status`} />
        {actions}
      </Stack>
      {children}
    </Paper>
  );
}

/** The message a turn was sent, as the person (or the lead) wrote it: Markdown, clamped to a few lines (the latest
 * turn's to a dozen), and the pictures sent with it (a message may be only pictures). */
function Message({ turn, latest, testId }: { turn: ChatTurn; latest: boolean; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box sx={{ bgcolor: "background.sunken", borderRadius: 2, px: 1.5, py: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 1 }} data-testid={`${testId}-message`}>
      {turn.message !== "" && (
        <ClampedContent
          // The latest turn's message is clamped later: it is open, yet its reply is what's new.
          collapsedHeight={latest ? TURN_CLAMP.latestMessage : TURN_CLAMP.message}
          moreLabel={t("playgrounds.chat.showMore")}
          lessLabel={t("playgrounds.chat.showLess")}
          testId={`${testId}-message-clamp`}
        >
          <MarkdownText markdown={turn.message} headingOffset={3} dense testId={`${testId}-message-text`} />
        </ClampedContent>
      )}
      <TurnPictures files={turn.files ?? []} testId={`${testId}-pictures`} />
    </Box>
  );
}

/** A turn's reply (its final text), clamped to about a dozen lines unless `open`. */
function Reply({ turn, open, testId }: { turn: ChatTurn; open: boolean; testId: string }) {
  const { t } = useTranslation();
  if (turn.reply === "") return null;
  return (
    <Box sx={{ display: "flex", gap: 1.25, minWidth: 0 }} data-testid={`${testId}-reply`}>
      <Avatar sx={{ width: 26, height: 26, bgcolor: "primary.main", color: "primary.contrastText", flex: "none" }}><AutoAwesomeRoundedIcon sx={{ fontSize: 16 }} /></Avatar>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography variant="caption" component="p" sx={{ color: "text.secondary", m: 0, mb: 0.25 }}>{t("playgrounds.chat.reply")}</Typography>
        <ClampedContent
          collapsedHeight={TURN_CLAMP.reply}
          defaultExpanded={open}
          moreLabel={t("playgrounds.chat.showMore")}
          lessLabel={t("playgrounds.chat.showLess")}
          testId={`${testId}-reply-clamp`}
        >
          <MarkdownText markdown={turn.reply} headingOffset={3} dense testId={`${testId}-reply-text`} />
        </ClampedContent>
      </Box>
    </Box>
  );
}

/** Why a turn ended without its reply: its error, unless it was stopped (its badge says so) or stopped on the limit. */
function TurnError({ turn, testId }: { turn: ChatTurn; testId: string }) {
  const { t } = useTranslation();
  if (turn.error === "" || turn.status === "cancelled" || turn.outcome === "limit_stopped") return null;
  return <InlineAlert severity="error" title={t("setup.runs.failed")} testId={`${testId}-error`}><span dir="auto">{turn.error}</span></InlineAlert>;
}

/** "Show the whole turn": its transcript, its latest steps first in view. */
function WholeTurnToggle({ open, onToggle, testId }: { open: boolean; onToggle: () => void; testId: string }) {
  const { t } = useTranslation();
  return (
    <Box>
      <Button size="small" onClick={onToggle} aria-expanded={open} data-testid={`${testId}-toggle`} sx={{ marginInlineStart: -0.75 }}>
        {t(open ? "playgrounds.chat.hideTurn" : "playgrounds.chat.showTurn")}
      </Button>
    </Box>
  );
}

/** An earlier turn: its message and its reply, both clamped, and its whole transcript when asked for (read once, from
 * its stream). */
function EarlierTurn({ slug, turn, when, testId }: { slug: string; turn: ChatTurn; when: (v: string) => string; testId: string }) {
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
  return (
    <TurnCard turn={turn} when={when} testId={testId}>
      <Message turn={turn} latest={false} testId={testId} />
      <TurnError turn={turn} testId={testId} />
      {open ? (
        failed ? <InlineAlert severity="error" testId={`${testId}-transcript-error`}>{t("playgrounds.chat.transcriptError")}</InlineAlert>
          : entries === null ? <LoadingLine testId={`${testId}-transcript-loading`}>{t("playgrounds.chat.transcriptLoading")}</LoadingLine>
            : <TranscriptView entries={entries} tail={TURN_CLAMP.steps} label={t("setup.runs.transcript")} emptyText={t("setup.runs.noTranscript")} testId={`${testId}-transcript`} />
      ) : <Reply turn={turn} open={false} testId={testId} />}
      <WholeTurnToggle open={open} onToggle={toggle} testId={testId} />
    </TurnCard>
  );
}

/** The latest turn, open and followed live (`useRun`): its message and reply whole; while it works (or when it ended
 * with no reply) its latest steps as they come, its cards, and Stop. */
function LatestTurn({ slug, instanceId, turn, staff, when, onEnded, testId }: {
  slug: string; instanceId: number; turn: ChatTurn; staff: boolean; when: (v: string) => string; onEnded: () => void; testId: string;
}) {
  const { t } = useTranslation();
  const follow = useRun(slug, turn, { start: (note) => sayToPlayground(instanceId, note) });
  const { run, entries, asks, live, error, busy, cancel, answer, resume } = follow;
  const [stopping, setStopping] = useState(false);
  const [whole, setWhole] = useState(false);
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
  // Ended with a reply: the reply, its transcript on request. Working, or ended without one: its latest steps.
  const replied = !live && current.reply !== "";
  const transcript = (
    <TranscriptView
      entries={entries}
      live={live}
      tail={whole ? TURN_CLAMP.steps : TURN_CLAMP.liveSteps}
      label={t("setup.runs.transcript")}
      emptyText={live ? t("setup.runs.waiting") : t("setup.runs.noTranscript")}
      afterTool={afterTool}
      testId={`${testId}-transcript`}
    />
  );
  return (
    <TurnCard
      turn={current}
      when={when}
      testId={testId}
      actions={live && (
        <Button size="small" variant="outlined" color="error" startIcon={<StopRoundedIcon />} onClick={() => setStopping(true)} disabled={!staff || busy} data-testid={`${testId}-cancel`}>
          {t("playgrounds.chat.stop")}
        </Button>
      )}
    >
      <Message turn={current} latest testId={testId} />
      <RunActivityLine run={current} testId={`${testId}-activity`} />
      <RunLimitNotice run={current} canResume={staff && !live && current.resumable === true} disabled={!staff || busy} onResume={(now) => void resume(now).then(onEnded)} testId={`${testId}-limit`} />
      {error !== null && (
        <InlineAlert severity="error" title={t("setup.runs.refused")} testId={`${testId}-refused`}><span dir="auto">{error}</span></InlineAlert>
      )}
      <TurnError turn={current} testId={testId} />
      <RunAsks asks={asks} staff={staff} onAnswer={answer} placed={placed} testId={`${testId}-asks`} />
      {replied ? (
        <>
          {whole ? transcript : <Reply turn={current} open testId={testId} />}
          <WholeTurnToggle open={whole} onToggle={() => setWhole(!whole)} testId={testId} />
        </>
      ) : transcript}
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
    </TurnCard>
  );
}
