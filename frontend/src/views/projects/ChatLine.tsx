import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";

import type { ChatSummary } from "../../api/types";
import { StateBadge } from "../../design-system/components/feedback";
import { compactNumber } from "../../lib/workspace/format";
import { useNow } from "../shared/useNow";
import { modelText } from "./playgroundChatState";
import { ageText } from "./playgroundFormat";

/** How often "2 hr. ago" reads the clock again. */
const AGO_TICK_MS = 60_000;

/**
 * **A chat in a list of a playground's chats**: its first words (the server's: no Markdown marks) with how it stands
 * beside them (working, waiting on the person, stopped on the usage limit), then when it was last used, its turns, its
 * model, how full its context is and what it cost. `openChip`: the open one says so in words; else the list marks it.
 */
export default function ChatLine({ chat, openChip = false, testId }: { chat: ChatSummary; openChip?: boolean; testId: string }) {
  const { t, i18n } = useTranslation();
  const now = useNow(AGO_TICK_MS);
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" }).format(new Date(chat.last));
  const cost = chat.cost_usd === null ? null : new Intl.NumberFormat(i18n.language, { style: "currency", currency: "USD" }).format(chat.cost_usd);
  const words = chat.first_message === "" ? t("playgrounds.chat.onlyPictures", { count: chat.files }) : chat.first_message;
  const model = modelText(chat);
  return (
    // `dir`: the page's, whatever the words' own; the words hug their side of it and are cut at their own end.
    <Box component="span" dir={i18n.dir()} sx={{ display: "flex", flexDirection: "column", gap: 0.25, minWidth: 0 }} data-testid={testId}>
      <Box component="span" sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0 }}>
        <Box component="span" dir={chat.first_message === "" ? undefined : "auto"} title={words} sx={{ flex: "0 1 auto", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{words}</Box>
        <Box component="span" sx={{ display: "flex", gap: 0.5, flex: "none", marginInlineStart: "auto" }}>
          {openChip && <Chip component="span" size="small" variant="outlined" label={t("playgrounds.chat.openNow")} />}
          {chat.state !== "" && (
            <StateBadge state={chat.state === "working" ? "running" : "waiting"} label={t(`playgrounds.chat.state.${chat.state}`)} size="small" testId={`${testId}-${chat.state}`} />
          )}
        </Box>
      </Box>
      <Box component="span" sx={{ display: "flex", flexWrap: "wrap", columnGap: 1.25, typography: "caption", color: "text.secondary" }}>
        <span title={t("playgrounds.chat.lastUsed", { when })}>{ageText(chat.last, now, i18n.language)}</span>
        <span>{t("playgrounds.chat.turnsCount", { count: chat.turns })}</span>
        {model !== "" && <span dir="ltr">{model}</span>}
        {chat.context !== null && <span title={t("playgrounds.chat.context")} dir="ltr">{compactNumber(chat.context, i18n.language)}{(chat.limit ?? chat.window) !== null && ` / ${compactNumber((chat.limit ?? chat.window) as number, i18n.language)}`}</span>}
        {cost !== null && <span dir="ltr">{cost}</span>}
      </Box>
    </Box>
  );
}
