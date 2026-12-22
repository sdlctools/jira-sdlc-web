import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import AdsClickRoundedIcon from "@mui/icons-material/AdsClickRounded";
import CloseRoundedIcon from "@mui/icons-material/CloseRounded";
import LinkRoundedIcon from "@mui/icons-material/LinkRounded";
import ScreenshotMonitorRoundedIcon from "@mui/icons-material/ScreenshotMonitorRounded";

import { InlineAlert } from "../../design-system/components/feedback";
import { IconAction } from "../../design-system/components/toolbars";
import { elementLabel } from "../../lib/extension";
import type { PageTools } from "./usePageTools";

/** One thing of the page that goes with the message, with its Remove. */
function PageChip({ icon, words, full, remove, onRemove, testId }: {
  icon: ReactNode; words: ReactNode; full: string; remove: string; onRemove: () => void; testId: string;
}) {
  return (
    <Box
      component="li"
      sx={{ display: "flex", alignItems: "center", gap: 0.75, maxWidth: "100%", minWidth: 0, border: 1, borderColor: "divider", borderRadius: 1, bgcolor: "background.sunken", paddingInlineStart: 1, typography: "caption" }}
      data-testid={testId}
    >
      {icon}
      <Box component="span" title={full} sx={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{words}</Box>
      <IconAction label={remove} onClick={onRemove} testId={`${testId}-remove`}><CloseRoundedIcon fontSize="small" /></IconAction>
    </Box>
  );
}

/** What of the page goes with the next message, shown above it: its address, and the element picked in it. */
export function PageChips({ tools, onRemoved, testId }: { tools: PageTools; onRemoved: () => void; testId: string }) {
  const { t } = useTranslation();
  const { address, element } = tools;
  if (address === null && element === null) return null;
  return (
    <Box component="ul" aria-label={t("playgrounds.chat.page.goes")} sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexWrap: "wrap", gap: 0.75, minWidth: 0 }} data-testid={testId}>
      {address !== null && (
        <PageChip
          icon={<LinkRoundedIcon sx={{ fontSize: 16 }} />}
          words={<span dir="ltr">{address.replace(/^https?:\/\//, "")}</span>}
          full={address}
          remove={t("playgrounds.chat.page.removeAddress")}
          onRemove={() => { tools.removeAddress(); onRemoved(); }}
          testId={`${testId}-address`}
        />
      )}
      {element !== null && (
        <PageChip
          icon={<AdsClickRoundedIcon sx={{ fontSize: 16 }} />}
          words={<span dir="auto">{elementLabel(element)}</span>}
          full={element.selector}
          remove={t("playgrounds.chat.page.removeElement")}
          onRemove={() => { tools.removeElement(); onRemoved(); }}
          testId={`${testId}-element`}
        />
      )}
    </Box>
  );
}

/** Choosing in the page, as buttons of the composer's row: an element, or an area to take a picture of. */
export function PageActions({ tools, disabled, testId }: { tools: PageTools; disabled: boolean; testId: string }) {
  const { t } = useTranslation();
  const off = disabled || tools.choosing !== null;
  return (
    <>
      <Button size="small" variant="outlined" startIcon={<AdsClickRoundedIcon />} onClick={tools.pick} disabled={off} data-testid={`${testId}-pick`}>
        {t("playgrounds.chat.page.pick")}
      </Button>
      <Button size="small" variant="outlined" startIcon={<ScreenshotMonitorRoundedIcon />} onClick={tools.takePicture} disabled={off} data-testid={`${testId}-picture`}>
        {t("playgrounds.chat.page.picture")}
      </Button>
    </>
  );
}

/** What choosing in the page is at: what to do there and how to end it, or why it couldn't be done. */
export function PageStatus({ tools, testId }: { tools: PageTools; testId: string }) {
  const { t } = useTranslation();
  const { choosing, problem } = tools;
  return (
    <Box role="status" sx={{ "&:empty": { display: "none" } }}>
      {choosing !== null && (
        <InlineAlert severity="info" dense action={<Button color="inherit" size="small" onClick={tools.cancel} data-testid={`${testId}-cancel`}>{t("playgrounds.chat.page.cancel")}</Button>} testId={`${testId}-choosing`}>
          {t(`playgrounds.chat.page.choosing.${choosing}`)}
        </InlineAlert>
      )}
      {problem !== null && (
        <InlineAlert severity="warning" dense testId={`${testId}-problem`}>
          {problem.why === "leave" && problem.shortcut !== ""
            ? t("playgrounds.chat.page.problem.leaveShortcut", { shortcut: problem.shortcut })
            : t(`playgrounds.chat.page.problem.${problem.why}`)}
        </InlineAlert>
      )}
    </Box>
  );
}
