import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Typography from "@mui/material/Typography";
import AddCommentRoundedIcon from "@mui/icons-material/AddCommentRounded";
import HistoryRoundedIcon from "@mui/icons-material/HistoryRounded";
import UndoRoundedIcon from "@mui/icons-material/UndoRounded";

import { getProfiles } from "../../api/profiles";
import type { ContextLevels } from "../../api/setup";
import type { ChatModel, ChatSummary } from "../../api/types";
import { visuallyHidden } from "../../design-system/components/a11y";
import { MeterChip } from "../../design-system/components/charts";
import { BaseDialog } from "../../design-system/components/dialogs";
import { StateBadge } from "../../design-system/components/feedback";
import { SelectField } from "../../design-system/components/forms";
import { PickerList } from "../../design-system/components/lists";
import { compactNumber, fullNumber } from "../../lib/workspace/format";
import { useLoad } from "../shared/useLoad";
import { modelText } from "./playgroundChatState";
import type { OpenChat } from "./useOpenChat";

type Props = {
  open: OpenChat;
  /** Every chat of the playground, the open one among them. */
  chats: readonly ChatSummary[];
  /** What the open chat runs on: its latest turn's, or what a new one would. */
  runsOn: ChatModel;
  /** The profile picked for its next message; null: as it runs now. */
  picked: number | null;
  onPick: (profile: { id: number; model: string } | null) => void;
  /** The first message on the picked model reads the whole conversation again. */
  costsMore: boolean;
  /** The context's shares (percent) worth a warning. */
  levels: ContextLevels;
  /** The chat is read, never sent to: neither New chat nor the model's choice. */
  closed: boolean;
  staff: boolean;
  onNew: () => void;
  /** From a new chat, back to the one it was started from; null: there is none. */
  onBack: (() => void) | null;
  onOpen: (chat: number) => void;
  /** The heading is read, not drawn: the panel around the chat has its own. */
  titleHidden: boolean;
  headingLevel: "h2" | "h3";
  testId: string;
};

/**
 * **A playground chat's header** (backlog 930, 934), at the top of the chat while it scrolls: the model that answers in it
 * (picked among the worker profiles, from the next message on), how full its context is, **New chat**, which sends
 * nothing (it turns into the way back until the first message goes), and **Previous chats**, each opened by a press.
 */
export default function ChatHeader({ open, chats, runsOn, picked, onPick, costsMore, levels, closed, staff, onNew, onBack, onOpen, titleHidden, headingLevel, testId }: Props) {
  const { t, i18n } = useTranslation();
  const [listing, setListing] = useState(false);
  const chat = chats.find((one) => one.id === open);
  const others = chats.filter((one) => one.id !== open).length;
  const context = chat?.context ?? null;
  const window = chat?.window ?? null;
  // Without the direction mark Hebrew's compact form ends in: the chip is left to right, and it would turn "/ 1M" around.
  const size = (v: number) => compactNumber(v, i18n.language).replace(/\u200f/g, "");
  const exact = (v: number) => fullNumber(v, i18n.language);
  return (
    <Box
      sx={{ position: "sticky", top: 0, zIndex: 3, bgcolor: "background.default", borderBottom: 1, borderColor: "divider", py: 1, display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1, minWidth: 0 }}
      data-testid={testId}
    >
      <Typography variant="h6" component={headingLevel} id={`${testId}-title`} sx={titleHidden ? visuallyHidden : undefined}>{t("playgrounds.chat.title")}</Typography>
      {closed ? <ModelName model={runsOn} testId={`${testId}-model`} /> : (
        <Box sx={{ flex: "1 1 140px", minWidth: 0, maxWidth: 280 }}>
          <ModelChoice runsOn={runsOn} picked={picked} onPick={onPick} disabled={!staff} testId={`${testId}-model`} />
        </Box>
      )}
      {context !== null && (
        <MeterChip
          value={context}
          max={window}
          label={t("playgrounds.chat.context")}
          text={window === null ? size(context) : t("playgrounds.chat.contextOf", { context: size(context), window: size(window) })}
          description={window === null ? t("playgrounds.chat.contextHelpNoWindow", { context: exact(context) }) : t("playgrounds.chat.contextHelp", { context: exact(context), window: exact(window) })}
          warnAt={levels.warn / 100}
          highAt={levels.high / 100}
          testId={`${testId}-context`}
        />
      )}
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, marginInlineStart: "auto" }}>
        {!closed && (open !== "new" || onBack !== null) && (
          <Button
            size="small"
            startIcon={onBack === null ? <AddCommentRoundedIcon /> : <UndoRoundedIcon sx={i18n.dir() === "rtl" ? { transform: "scaleX(-1)" } : undefined} />}
            onClick={onBack ?? onNew}
            disabled={!staff && onBack === null}
            data-testid={`${testId}-new`}
          >
            {t(onBack === null ? "playgrounds.chat.newChat" : "playgrounds.chat.backToChat")}
          </Button>
        )}
        {others > 0 && (
          <Button size="small" startIcon={<HistoryRoundedIcon />} onClick={() => setListing(true)} aria-haspopup="dialog" data-testid={`${testId}-previous`}>
            {t("playgrounds.chat.previousChats", { n: fullNumber(others, i18n.language) })}
          </Button>
        )}
      </Box>
      <Typography variant="caption" component="p" role="status" sx={costsMore ? { flexBasis: "100%", m: 0, color: "text.secondary" } : visuallyHidden} data-testid={`${testId}-costs-more`}>
        {costsMore ? t("playgrounds.chat.modelCostsMore") : null}
      </Typography>
      <BaseDialog
        open={listing}
        onClose={() => setListing(false)}
        title={t("playgrounds.chat.chatsTitle")}
        width="sm"
        dividers
        actions={<Button onClick={() => setListing(false)}>{t("playgrounds.chat.closeChats")}</Button>}
        testId={`${testId}-chats`}
        // As wide as a side panel allows.
        dialogProps={{ sx: { "& .MuiDialog-paper": { mx: { xs: 1, sm: 4 }, width: { xs: "calc(100% - 16px)" } }, "& .MuiDialogContent-root": { px: { xs: 1, sm: 3 } } } }}
      >
        <PickerList
          ariaLabel={t("playgrounds.chat.chatsTitle")}
          items={chats.map((one) => ({ id: String(one.id), label: <ChatLine chat={one} open={one.id === open} testId={`${testId}-chats-line-${one.id}`} /> }))}
          value={open === "new" ? undefined : String(open)}
          onChange={(id) => { setListing(false); if (id !== null && Number(id) !== open) onOpen(Number(id)); }}
          testId={`${testId}-chats-list`}
        />
      </BaseDialog>
    </Box>
  );
}

/** A chat in the list: its first words, then when it started, its turns and its cost, and whether it is the open one or
 * is working now. */
function ChatLine({ chat, open, testId }: { chat: ChatSummary; open: boolean; testId: string }) {
  const { t, i18n } = useTranslation();
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(chat.started));
  const cost = chat.cost_usd === null ? null : new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(chat.cost_usd);
  return (
    <Box component="span" sx={{ display: "flex", flexDirection: "column", gap: 0.25, py: 0.5, minWidth: 0 }} data-testid={testId}>
      <Box component="span" dir={chat.first_message === "" ? undefined : "auto"} sx={{ overflowWrap: "anywhere", display: "-webkit-box", WebkitBoxOrient: "vertical", WebkitLineClamp: 2, overflow: "hidden" }}>
        {chat.first_message === "" ? t("playgrounds.chat.onlyPictures", { count: chat.files }) : chat.first_message}
      </Box>
      <Box component="span" dir={i18n.dir()} sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: 1, rowGap: 0.5, typography: "caption", color: "text.secondary" }}>
        <span>{when}</span>
        <span>{t("playgrounds.chat.turnsCount", { count: chat.turns })}</span>
        {cost !== null && <span dir="ltr">{cost}</span>}
        {open && <Chip component="span" size="small" variant="outlined" label={t("playgrounds.chat.openNow")} />}
        {chat.live !== null && <StateBadge state="running" label={t("playgrounds.chat.workingNow")} size="small" testId={`${testId}-working`} />}
      </Box>
    </Box>
  );
}

/** The model that answers, in people's words, its profile's own name on hover. */
export function ModelName({ model, testId }: { model: ChatModel; testId: string }) {
  const { t } = useTranslation();
  const text = modelText(model);
  return (
    <Typography variant="caption" component="span" dir={text === "" ? undefined : "ltr"} title={model.profile?.name} sx={{ color: "text.secondary" }} data-testid={testId}>
      {text === "" ? t("setup.runs.profile.none") : text}
    </Typography>
  );
}

/**
 * The model of the chat's next message: Settings' worker profiles that aren't retired, never a free model name. What the
 * chat runs on is a choice of its own when no profile is it now: a built-in default, or a profile retired or edited since.
 */
function ModelChoice({ runsOn, picked, onPick, disabled, testId }: { runsOn: ChatModel; picked: number | null; onPick: Props["onPick"]; disabled: boolean; testId: string }) {
  const { t } = useTranslation();
  const loaded = useLoad(() => getProfiles(), "profiles");
  const usable = (loaded.data?.profiles ?? []).filter((p) => !p.retired);
  const current = usable.find((p) => p.id === runsOn.profile?.id && p.model === runsOn.model && p.effort === runsOn.effort);
  const label = (model: ChatModel, name: string | undefined) => {
    const text = modelText(model) || t("setup.runs.profile.none");
    return (
      // Cut at its own end where the field is narrow, on a right-to-left page too: the model first, always.
      <Box component="span" dir="ltr" title={name === undefined ? text : `${text} · ${name}`} sx={{ display: "inline-block", maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", verticalAlign: "bottom" }}>
        {text}
        {name !== undefined && <Box component="span" sx={{ color: "text.secondary" }}>{` · ${name}`}</Box>}
      </Box>
    );
  };
  return (
    <SelectField
      label={t("playgrounds.chat.model")}
      value={picked !== null ? String(picked) : current === undefined ? "" : String(current.id)}
      onChange={(value) => {
        const profile = usable.find((p) => String(p.id) === value);
        onPick(profile === undefined || profile === current ? null : profile);
      }}
      emptyOption={current === undefined ? label(runsOn, runsOn.profile?.name) : undefined}
      options={usable.map((p) => ({ value: String(p.id), label: label({ profile: p, model: p.model, effort: p.effort }, p.name) }))}
      helperText={loaded.error !== undefined ? t("playgrounds.chat.modelsError") : undefined}
      disabled={disabled}
      fullWidth
      testId={testId}
    />
  );
}
