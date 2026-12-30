import { useEffect, useMemo, useRef, useState, type ClipboardEvent, type DragEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import AccountTreeRoundedIcon from "@mui/icons-material/AccountTreeRounded";
import AddPhotoAlternateRoundedIcon from "@mui/icons-material/AddPhotoAlternateRounded";
import AutoAwesomeRoundedIcon from "@mui/icons-material/AutoAwesomeRounded";
import PersonRoundedIcon from "@mui/icons-material/PersonRounded";
import SendRoundedIcon from "@mui/icons-material/SendRounded";
import StopRoundedIcon from "@mui/icons-material/StopRounded";

import { refusalText } from "../../api/client";
import { isActivity, type AppEvent } from "../../api/events";
import { askToResumeSubagents, getRunStream, type RunEntry } from "../../api/setup";
import type { ChatTurn } from "../../api/types";
import { sayToPlayground } from "../../api/workspace";
import { ConfirmDialog } from "../../design-system/components/dialogs";
import { DurationText, InlineAlert, StateBadge } from "../../design-system/components/feedback";
import { FileInputButton, TextInputField } from "../../design-system/components/forms";
import { withPage } from "../../lib/extension";
import { ClampedContent } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { MarkdownText } from "../../design-system/patterns/content";
import SignInHint from "../shared/SignInHint";
import TranscriptView from "../shared/TranscriptView";
import { LIVE_POLL_MS } from "../shared/pollPeriods";
import { CONTEXT_LEVELS_DEFAULT } from "../shared/runNumbers";
import { useEventRefresh } from "../shared/useEventRefresh";
import RunAsks, { Decided } from "./AskCards";
import ChatHeader, { ModelName, SubagentsModel, type SubagentsPick } from "./ChatHeader";
import { PendingAttachments, TurnPictures } from "./ChatPictures";
import { ElementTile, PageActions, PageAddress, PageStatus } from "./PageToolsParts";
import { pastedPictures, PICTURE_MAX_MB, PICTURE_TYPES, PICTURES_MAX, usePendingPictures } from "./chatPictures";
import { RunActivityLine, RunLimitNotice, RunNotices } from "./RunActivity";
import { RoomNote } from "./RunContextLimit";
import { runBadge } from "./runActivityState";
import { isLive, isStopping, useRun } from "./useSetupRun";
import TurnWords from "./TurnWords";
import UnfinishedSubagents from "./UnfinishedSubagents";
import { useOpenChat, type OpenChat, type OpenChatRead } from "./useOpenChat";
import type { PageTools } from "./usePageTools";
import { shortSession, TURN_CLAMP, unsent } from "./playgroundChatState";

/** The subagents a turn's message led to (`PlaygroundAgents`): how many, and the way to them. */
export type TurnAgents = { of: (turn: number) => { count: number; working: number } | null; open: (turn: number) => void };

type Props = {
  slug: string;
  instanceId: number;
  /** A staff user is signed in: without one the composer and the cards show disabled, with a sign-in hint. */
  staff: boolean;
  /** The playground's worktree is gone, or it was converted to an issue: the chat is read, never sent to. */
  readOnly?: boolean;
  /** A turn ended, in whichever chat: what the worktree holds may have changed (its commits). */
  onTurnEnded?: () => void;
  /** The subagents beside it, where the screen shows them. */
  agents?: TurnAgents;
  headingLevel?: "h2" | "h3";
  /** In the Chrome extension's side panel (`PlaygroundPanelMain`): no introduction, and it opens at its latest turn. */
  panel?: boolean;
  /** What the extension adds there: the page beside the chat, and choosing in it. */
  tools?: PageTools | null;
  /** Which chat is open, read by a screen that shows more of the chats beside it; absent, the chat reads it itself. */
  read?: OpenChatRead;
  /** The screen lists the chats beside it (`PlaygroundChats`): the header lists none, and has no New chat. */
  listed?: boolean;
  /** It is on screen, not under another tab. */
  visible?: boolean;
  testId: string;
};

/** An event that may change the chats: a turn of one or the run holding its worktree (`held_by`), or a new playground
 * turn or Convert to issue queued in its project (another tab, `jsw playground say`; a convert holds the worktree, so
 * the chat takes no message while it runs). Never a run's activity, which the live turn patches in itself. */
const aboutChat = (slug: string, instanceId: number, runs: ReadonlySet<number>) => (event: AppEvent) =>
  (event.type === "instance.agent_linked" && event.subject_id === instanceId) ||  // a linked subagent at work holds a message back
  (event.type.startsWith("ask.") && runs.has(Number(event.payload.run))) ||  // a chat waits on the person, or no more
  !isActivity(event) && event.subject_type === "Run" &&
  (runs.has(event.subject_id) || (event.project_slug === slug && (event.payload.kind === "playground" || event.payload.kind === "convert")));

/**
 * **A playground's chat** (JSW-124): a Claude session in its worktree, a turn per message. Each message is a run (kind
 * `playground`), the first starting a session and every later one resuming it, so the turns read as one conversation:
 * each earlier turn its message and its reply (its whole transcript on request), the latest one followed live (its
 * transcript, its question and permission cards, Stop). The composer sends the next message once the turn before has
 * ended; the server says why it can't (`refusal`). The lead sends the same through `jsw playground say`.
 *
 * A playground has **several chats** (backlog 930), one shown at a time (`useOpenChat`): the page's list of them
 * (`PlaygroundChats`, backlog 990), or where there is none beside it the chat's own header (`ChatHeader`), opens a
 * new one or a previous one, and a message goes to the chat that is open, on the model picked for it there. One turn at a
 * time in the worktree: while another chat works, that is said here, with a way to it. What is being written, its
 * pictures included, stays in the composer whichever chat is open.
 *
 * While a lead's linked subagent works in the worktree a message waits, as beside a run; the person may send it anyway.
 * A message that led to subagents says how many, and leads to them (`agents`); a turn that went on without some of them
 * names those, and one press sends the chat the message that asks to resume the ones the usage limit stopped
 * (`UnfinishedSubagents`).
 *
 * Pictures (backlog 917) are pasted, dropped on the composer or picked, shown there with a Remove each, and sent with the
 * message in one request, so a refusal leaves both in place; a paste with text in it stays a text paste. In the Chrome
 * extension's side panel (`tools`) the page's address, an element picked in it and pictures of it go too, the first two as
 * words after the message (`withPage`).
 */
export default function PlaygroundChat({ read, ...props }: Props) {
  // Another playground's chats start from nothing of this one's.
  return read === undefined ? <OwnChats key={props.instanceId} {...props} /> : <Chats key={props.instanceId} read={read} {...props} />;
}

function OwnChats(props: Omit<Props, "read">) {
  return <Chats {...props} read={useOpenChat(props.instanceId)} />;
}

function Chats({ slug, instanceId, staff, readOnly = false, onTurnEnded, agents, headingLevel = "h2", panel = false, tools = null, read, listed = false, visible = true, testId }: Props & { read: OpenChatRead }) {
  const { t, i18n } = useTranslation();
  const { direction } = useTheme();  // the send arrow points the way the text runs
  const { data: shown, error, open, before, visits, turns, load, show, sent } = read;
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [refusal, setRefused] = useState<{ visit: number; text: string } | null>(null);
  const refused = refusal?.visit === visits ? refusal.text : null;  // said of the chat it was sent from
  // The profiles picked for each chat's next message, its own and its subagents', until it goes.
  const [picks, setPicks] = useState<Partial<Record<OpenChat, { id: number; model: string }>>>({});
  const [subagentPicks, setSubagentPicks] = useState<Partial<Record<OpenChat, SubagentsPick>>>({});
  const { pictures, refused: picturesRefused, add: addPictures, remove: removePictures } = usePendingPictures();
  const [dropping, setDropping] = useState(false);
  const live = shown?.live ?? null;
  const runIds = useMemo(() => new Set([...(turns ?? []).map((turn) => turn.id), ...[live, shown?.held_by ?? null].filter((id) => id !== null)]), [turns, live, shown]);
  const waits = shown?.can_go_on === true;
  useEventRefresh(aboutChat(slug, instanceId, runIds), () => void load(), { active: live !== null || shown?.held_by != null || waits, fallbackMs: LIVE_POLL_MS, pollWhileUp: waits });
  const wasLive = useRef(live);
  useEffect(() => {
    if (wasLive.current !== null && wasLive.current !== live) onTurnEnded?.();
    wasLive.current = live;
    // `onTurnEnded` is a fresh closure each render; only the turn under way matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [live]);

  // A picture taken in the page is the composer's as any other: through the latest `addPictures`, which counts them.
  const takePicture = useRef(addPictures);
  useEffect(() => { takePicture.current = addPictures; });
  const onPicture = tools?.onPicture;
  useEffect(() => onPicture?.((file) => takePicture.current([file])), [onPicture]);
  const end = useRef<HTMLDivElement>(null);
  // A chat opens at its latest turn: in the panel from the start, on a page once the person has gone to another. Again
  // once the extension's part has joined the composer, which it makes taller.
  const drawn = turns === null ? "" : `${open} ${visits}${tools === null ? "" : " and tools"}`;
  const scrolled = useRef("");
  useEffect(() => {
    if (!visible || (!panel && visits === 0) || drawn === "" || drawn === scrolled.current) return;
    scrolled.current = drawn;
    end.current?.scrollIntoView?.({ block: "end" });
  }, [visible, panel, visits, drawn]);
  // A new chat was asked for: its message is what's next, once the field is on screen.
  const messageId = `${testId}-message-box`;
  const focused = useRef(visits);
  useEffect(() => {
    if (!visible || open === null || focused.current === visits) return;
    focused.current = visits;
    if (open === "new") document.getElementById(messageId)?.focus();
  }, [visible, open, visits, messageId]);

  if (shown === null || open === null) {
    if (error === undefined) return <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.chat.loading")}</LoadingLine>;
    return <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.chat.loadError")}</InlineAlert>;
  }
  const latest = turns?.at(-1) ?? null;
  const chat = shown.chats.find((one) => one.id === open);
  const runsOn = chat ?? shown.default_profile;
  const picked = picks[open] ?? null;
  const subagentsPicked = subagentPicks[open] ?? null;
  const working = shown.chats.find((one) => one.live !== null && one.id !== open);
  const startsNew = chat !== undefined && !chat.resumable && chat.live === null;  // no session was made for a message to go on with
  // How much room the chat has left (`resume` is the open chat's): little is said before the message goes, none stops it.
  const resume = open === "new" || startsNew ? null : shown.resume ?? null;
  const room = resume?.state === undefined ? null : { context: resume.context, limit: resume.limit ?? null, state: resume.state };
  const full = room?.state === "none";
  const closed = readOnly || shown.playground.kind !== "playground";
  const nothing = draft.trim() === "" && pictures.length === 0;
  const when = (v: string) => new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(v));
  const go = (to: OpenChat) => void show(to);
  // To this chat, as a message of the person's: when none can go, neither can it.
  const ask = { disabled: !staff || closed || shown.refusal !== "", why: working === undefined && !waits ? shown.refusal : "", done: () => void load() };
  const send = (anyway = false) => {
    const message = draft.trim();
    if (nothing) return;
    setSending(true);
    setRefused(null);
    sayToPlayground(instanceId, tools === null ? message : withPage(message, tools), {
      ...(open === "new" ? { fresh: true } : { chat: open }),
      ...(picked === null ? {} : { profile: picked.id }),
      ...(subagentsPicked === null ? {} : { subagents: subagentsPicked }),
      images: pictures.map((p) => p.file),
      ...(anyway ? { anyway: true } : {}),
      ...(room?.state === "little" ? { little_room: true } : {}),  // said above the message: no word on a subagent at work
    }).then(
      (turn) => {
        setDraft((now) => unsent(now, draft));
        removePictures(pictures);
        tools?.sent();
        // The chat runs on what was picked once it is read again; one picked meanwhile is the next message's.
        void sent(open, turn.chat).then(() => {
          setPicks((now) => ((now[open] ?? null) === picked ? { ...now, [open]: undefined } : now));
          setSubagentPicks((now) => ((now[open] ?? null) === subagentsPicked ? { ...now, [open]: undefined } : now));
        });
      },
      (cause: unknown) => setRefused({ visit: visits, text: refusalText(cause) }),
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

  return (
    <Box component="section" aria-labelledby={`${testId}-header-title`} data-testid={testId} sx={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
      <ChatHeader
        open={open}
        chats={shown.chats}
        runsOn={runsOn}
        picked={picked?.id ?? null}
        onPick={(profile) => setPicks((now) => ({ ...now, [open]: profile ?? undefined }))}
        subagents={chat?.subagents ?? null}
        subagentsPicked={subagentsPicked}
        onPickSubagents={(pick) => setSubagentPicks((now) => ({ ...now, [open]: pick ?? undefined }))}
        costsMore={picked !== null && chat?.resumable === true && picked.model !== chat.model}
        levels={latest?.context_levels ?? CONTEXT_LEVELS_DEFAULT}
        closed={closed}
        staff={staff}
        onNew={() => go("new")}
        onBack={open === "new" && before !== null ? () => go(before) : null}
        onOpen={go}
        listed={listed}
        titleHidden={panel}
        headingLevel={headingLevel}
        testId={`${testId}-header`}
      />
      {!panel && <Typography variant="body2" sx={{ color: "text.secondary" }}>{t(closed ? "playgrounds.chat.introKept" : "playgrounds.chat.intro")}</Typography>}
      {turns !== null && shown.count > turns.length && open !== "new" && (
        <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-older`}>{t("playgrounds.chat.older", { count: shown.count - turns.length })}</Typography>
      )}
      {turns === null ? (
        error === undefined ? <LoadingLine testId={`${testId}-loading`}>{t("playgrounds.chat.loading")}</LoadingLine>
          : <InlineAlert severity="error" testId={`${testId}-error`}>{t("playgrounds.chat.loadError")}</InlineAlert>
      ) : turns.length === 0 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }} data-testid={`${testId}-empty`}>
          {t(closed ? "playgrounds.chat.emptyKept" : shown.chats.length > 0 ? "playgrounds.chat.emptyNew" : "playgrounds.chat.empty")}
        </Typography>
      ) : (
        <Box component="ol" aria-label={t("playgrounds.chat.turns")} sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexDirection: "column", gap: 2 }}>
          {turns.map((turn) => {
            const id = `${testId}-turn-${turn.id}`;
            return (
              <Box component="li" key={turn.id} sx={{ minWidth: 0 }}>
                {turn === latest ? (
                  <LatestTurn
                    key={turn.id}
                    slug={slug}
                    instanceId={instanceId}
                    turn={turn}
                    staff={staff && !closed}
                    when={when}
                    onEnded={() => void load()}
                    ask={closed ? undefined : ask}
                    agents={agents}
                    testId={id}
                  />
                ) : <EarlierTurn slug={slug} turn={turn} when={when} ask={closed ? undefined : ask} agents={agents} testId={id} />}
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
          onSubmit={(e) => { e.preventDefault(); if (shown.refusal === "" && !full) send(); }}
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
          {working !== undefined && (
            <InlineAlert severity="info" dense testId={`${testId}-other-working`}>
              {t("playgrounds.chat.otherWorking")}{" "}
              <Button size="small" onClick={() => go(working.id)} data-testid={`${testId}-open-working`}>{t("playgrounds.chat.openWorking")}</Button>
            </InlineAlert>
          )}
          {waits && (
            <InlineAlert
              severity="warning"
              dense
              action={(
                <Button size="small" color="inherit" disabled={!staff || sending || turns === null || nothing || full} onClick={() => send(true)} data-testid={`${testId}-send-anyway`}>
                  {t("playgrounds.agents.wait.send")}
                </Button>
              )}
              testId={`${testId}-waits`}
            >
              {t("playgrounds.agents.wait.chat")}
            </InlineAlert>
          )}
          {live === null && <RoomNote room={room} chat testId={`${testId}-room`} />}
          {tools !== null && <PageAddress tools={tools} onRemoved={() => document.getElementById(messageId)?.focus()} testId={`${testId}-page-address`} />}
          <TextInputField
            label={t("playgrounds.chat.message")}
            helperText={shown.refusal !== "" && working === undefined && !waits ? shown.refusal : undefined}
            placeholder={t(open === "new" || startsNew ? "playgrounds.chat.messageNew" : "playgrounds.chat.messageHelp")}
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
            {startsNew && (
              <Typography variant="caption" sx={{ color: "text.secondary" }} data-testid={`${testId}-starts-new`}>{t("playgrounds.chat.startsNew")}</Typography>
            )}
            <Button
              type="submit"
              variant="contained"
              startIcon={<SendRoundedIcon style={direction === "rtl" ? { transform: "scaleX(-1)" } : undefined} />}
              disabled={!staff || sending || turns === null || nothing || full || shown.refusal !== ""}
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

/** A turn's card: who sent it and when, its figures (the model it ran on, its subagents' when it was fixed, how long, its own cost, its session) and its state, then what it holds. */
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
        <Stack direction="row" component="span" sx={{ alignItems: "center", flexWrap: "wrap", columnGap: 1, color: "text.secondary", "& time": { typography: "caption" } }} data-testid={`${testId}-figures`}>
          {turn.model !== "" && <ModelName model={turn} testId={`${testId}-model`} />}
          {turn.subagents != null && <SubagentsModel model={turn.subagents} testId={`${testId}-subagents-model`} />}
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
          <TurnWords message={turn.message} testId={`${testId}-message-text`} />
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

/** Why a turn ended without its reply, or before its work was done: its context limit, or its error, unless it was stopped (its badge says so) or stopped on the limit. */
function TurnError({ turn, testId }: { turn: ChatTurn; testId: string }) {
  const { t } = useTranslation();
  if (turn.outcome === "context_limit") return <InlineAlert severity="warning" title={t("setup.runs.contextLimit.title")} testId={`${testId}-context-limit`}>{t("setup.runs.contextLimit.chat")}</InlineAlert>;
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

/** "2 subagents worked on this": to them, in the tab beside the chats. Nothing for a turn that used none. */
function TurnSubagents({ turn, agents, testId }: { turn: ChatTurn; agents: TurnAgents | undefined; testId: string }) {
  const { t } = useTranslation();
  const found = agents?.of(turn.id) ?? null;
  if (agents === undefined || found === null) return null;
  return (
    <Box>
      <Button size="small" startIcon={<AccountTreeRoundedIcon />} onClick={() => agents.open(turn.id)} data-testid={`${testId}-agents`} sx={{ marginInlineStart: -0.75 }}>
        {found.working > 0 ? t("playgrounds.agents.workOnThis", { count: found.count }) : t("playgrounds.agents.workedOnThis", { count: found.count })}
      </Button>
    </Box>
  );
}

/** Sending the chat the request to resume a turn's subagents: whether it can't be now, and why; `done` once it went. */
type Asking = { disabled: boolean; why: string; done: () => void };

function TurnUnfinished({ slug, turn, ask, resumes = false, testId }: { slug: string; turn: ChatTurn; ask: Asking | undefined; resumes?: boolean; testId: string }) {
  return (
    <UnfinishedSubagents
      run={turn}
      chat
      onAsk={ask === undefined ? undefined : () => askToResumeSubagents(slug, turn.id, turn.room?.state === "little").then(ask.done)}
      disabled={ask?.disabled}
      why={ask?.why}
      resumes={resumes}
      testId={`${testId}-unfinished`}
    />
  );
}

/** An earlier turn: its message and its reply, both clamped, and its whole transcript when asked for (read once, from
 * its stream). */
function EarlierTurn({ slug, turn, when, ask, agents, testId }: { slug: string; turn: ChatTurn; when: (v: string) => string; ask: Asking | undefined; agents?: TurnAgents; testId: string }) {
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
      <TurnUnfinished slug={slug} turn={turn} ask={ask} testId={testId} />
      <TurnSubagents turn={turn} agents={agents} testId={testId} />
      <WholeTurnToggle open={open} onToggle={toggle} testId={testId} />
    </TurnCard>
  );
}

/** The latest turn, open and followed live (`useRun`): its message and reply whole; while it works (or when it ended
 * with no reply) its latest steps as they come, its cards, and Stop. */
function LatestTurn({ slug, instanceId, turn, staff, when, onEnded, ask, agents, testId }: {
  slug: string; instanceId: number; turn: ChatTurn; staff: boolean; when: (v: string) => string; onEnded: () => void; ask: Asking | undefined; agents?: TurnAgents; testId: string;
}) {
  const { t } = useTranslation();
  const follow = useRun(slug, turn, { start: (note) => sayToPlayground(instanceId, note, { chat: turn.chat }) });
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
      actions={live && !isStopping(run) && (
        <Button size="small" variant="outlined" color="error" startIcon={<StopRoundedIcon />} onClick={() => setStopping(true)} disabled={!staff || busy} data-testid={`${testId}-cancel`}>
          {t("playgrounds.chat.stop")}
        </Button>
      )}
    >
      <Message turn={current} latest testId={testId} />
      <RunActivityLine run={current} testId={`${testId}-activity`} />
      <RunNotices run={current} testId={`${testId}-notice`} />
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
      {!live && <TurnUnfinished slug={slug} turn={current} ask={ask} resumes={ask !== undefined && current.resumable === true} testId={testId} />}
      <TurnSubagents turn={current} agents={agents} testId={testId} />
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
