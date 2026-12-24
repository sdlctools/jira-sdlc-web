import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import AddCommentRoundedIcon from "@mui/icons-material/AddCommentRounded";

import { PickerList } from "../../design-system/components/lists";
import { LoadingLine } from "../../design-system/components/states";
import { fullNumber } from "../../lib/workspace/format";
import ChatLine from "./ChatLine";
import type { OpenChat, OpenChatRead } from "./useOpenChat";

/** How many chats the section shows before "Show all"; the open one is always among them, one more when it is older. */
export const CHATS_SHOWN = 3;
/** The whole list's height, px: it scrolls, so what is under the section stays in sight. */
const LIST_MAX_PX = 300;
/** How many chats a low window leaves in sight; a list this short never shrinks. */
const CHATS_KEPT = 2;
/** What a low window leaves of a longer list, px: that many, their second line wrapped (82 px each; 62 on one line). */
const LIST_MIN_PX = 164;
/** The section around its list, px: its border, padding and title; then "Show all". They never shrink. */
const FRAME_PX = 60;
const ALL_PX = 35;
const NEW = "new";

/**
 * **A playground's chats**, in the page's right column under its services (backlog 990): the newest first, the open one
 * marked, each saying how it stands (`ChatLine`); a press opens it in the column beside. The latest few, the rest on
 * request, in a list that scrolls. **New chat** opens an empty one, which stands at the top until its first message goes.
 * It shares the chat's own read (`useOpenChat`), so the two never disagree; the chat's header then lists none.
 */
export default function PlaygroundChats({ read, onOpen, staff, closed, testId }: {
  read: OpenChatRead;
  onOpen: (chat: OpenChat) => void;
  staff: boolean;
  /** Discarded: its chats are read, no new one is started. */
  closed: boolean;
  testId: string;
}) {
  const { t, i18n } = useTranslation();
  const [all, setAll] = useState(false);
  const { data, open, error } = read;
  if (data === null && error !== undefined) return null;  // the chat beside it says so
  const chats = data?.chats ?? [];
  const shown = all ? chats : chats.filter((chat, i) => i < CHATS_SHOWN || chat.id === open);
  const starting = open === NEW && chats.length > 0;  // with none yet, the line under the title says it
  const items = [
    ...(starting ? [{ id: NEW, label: <NewLine testId={`${testId}-line-new`} /> }] : []),
    ...shown.map((chat) => ({ id: String(chat.id), label: <ChatLine chat={chat} testId={`${testId}-line-${chat.id}`} /> })),
  ];
  const more = chats.length > CHATS_SHOWN;
  // The section shrinks in a low window, never its list below its minimum: the column scrolls instead (`PlaygroundSide`).
  const shrinks = items.length > CHATS_KEPT;
  const size = shrinks ? { flex: "0 1 auto", minHeight: LIST_MIN_PX + FRAME_PX + (more ? ALL_PX : 0) } : { flex: "none" };
  return (
    <Paper variant="outlined" component="section" aria-labelledby={`${testId}-title`} data-testid={testId} sx={{ borderRadius: 2, py: 1.5, minWidth: 0, ...size, display: "flex", flexDirection: "column" }}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 1, px: 2, mb: 0.5, minHeight: 30, flex: "none" }}>
        <Typography variant="subtitle2" component="h2" id={`${testId}-title`}>{t("playgrounds.chats.title")}</Typography>
        <Box sx={{ flexGrow: 1 }} />
        {!closed && open !== null && open !== NEW && (
          <Button size="small" startIcon={<AddCommentRoundedIcon />} onClick={() => onOpen(NEW)} disabled={!staff} sx={{ marginInlineEnd: -0.75 }} data-testid={`${testId}-new`}>
            {t("playgrounds.chat.newChat")}
          </Button>
        )}
      </Stack>
      {data === null ? <Box sx={{ px: 2 }}><LoadingLine testId={`${testId}-loading`}>{t("playgrounds.chats.loading")}</LoadingLine></Box>
        : chats.length === 0 ? (
          <Typography variant="body2" sx={{ color: "text.secondary", px: 2 }} data-testid={`${testId}-none`}>{t(closed ? "playgrounds.chat.emptyKept" : "playgrounds.chats.none")}</Typography>
        ) : (
          <Box sx={{ px: 1, minHeight: shrinks ? LIST_MIN_PX : 0, overflowY: "auto", ...(all && { maxHeight: LIST_MAX_PX }) }} data-testid={`${testId}-scroll`}>
            <PickerList
              ariaLabel={t("playgrounds.chat.chatsTitle")}
              items={items}
              value={open === null ? undefined : String(open)}
              onChange={(id) => { if (id !== null) onOpen(id === NEW ? NEW : Number(id)); }}
              testId={`${testId}-list`}
            />
          </Box>
        )}
      {more && (
        <Box sx={{ px: 1.5, pt: 0.5, flex: "none" }}>
          <Button size="small" onClick={() => setAll(!all)} aria-expanded={all} data-testid={`${testId}-all`}>
            {all ? t("playgrounds.chats.fewer") : t("playgrounds.chats.all", { n: fullNumber(chats.length, i18n.language) })}
          </Button>
        </Box>
      )}
    </Paper>
  );
}

/** The new chat, before its first message. */
function NewLine({ testId }: { testId: string }) {
  const { t, i18n } = useTranslation();
  return (
    <Box component="span" dir={i18n.dir()} sx={{ display: "flex", flexDirection: "column", gap: 0.25 }} data-testid={testId}>
      <span>{t("playgrounds.chat.newChat")}</span>
      <Box component="span" sx={{ typography: "caption", color: "text.secondary" }}>{t("playgrounds.chats.newHelp")}</Box>
    </Box>
  );
}
