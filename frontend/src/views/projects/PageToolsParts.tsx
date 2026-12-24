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
import { elementParts, type PickedElement } from "../../lib/extension";
import { TILE_PX } from "./ChatPictures";
import type { PageTools } from "./usePageTools";

/** The page's address, which goes with the next message by itself: a chip above it, with its Remove. */
export function PageAddress({ tools, onRemoved, testId }: { tools: PageTools; onRemoved: () => void; testId: string }) {
  const { t } = useTranslation();
  const { address } = tools;
  if (address === null) return null;
  return (
    <AddressChip address={address} testId={testId}>
      <IconAction label={t("playgrounds.chat.page.removeAddress")} onClick={() => { tools.removeAddress(); onRemoved(); }} testId={`${testId}-remove`}>
        <CloseRoundedIcon fontSize="small" />
      </IconAction>
    </AddressChip>
  );
}

/** An address of the running app, in one line, and what acts on it (`children`): in the composer, and in a sent message. */
export function AddressChip({ address, children, testId }: { address: string; children?: ReactNode; testId: string }) {
  return (
    <Box
      sx={{ display: "flex", alignItems: "center", gap: 0.75, alignSelf: "flex-start", maxWidth: "100%", minWidth: 0, border: 1, borderColor: "divider", borderRadius: 1, bgcolor: "background.sunken", paddingInlineStart: 1, ...(children === undefined && { paddingInlineEnd: 1, py: 0.25 }), typography: "caption" }}
      data-testid={testId}
    >
      <LinkRoundedIcon sx={{ fontSize: 16 }} />
      <Box component="span" title={address} dir="ltr" sx={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{address.replace(/^https?:\/\//, "")}</Box>
      {children}
    </Box>
  );
}

/** The element picked in the page, as one of the message's attachments: a tile the size of a picture's, on a tinted
 * ground, with what it is, what it says and where it is; the whole of each in its name and on hover. */
export function ElementTile({ element, testId }: { element: PickedElement; testId: string }) {
  const { t } = useTranslation();
  const { what, says, where } = elementParts(element);
  const whole = t("playgrounds.chat.page.element", { element: [what, ...(says === "" ? [] : [`“${says}”`]), ...element.components.slice(-1), element.selector].join(" · ") });
  const line = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: "100%" } as const;
  return (
    <Box
      role="img" aria-label={whole} title={whole} data-testid={testId}
      sx={{ width: TILE_PX, height: TILE_PX, px: 0.75, py: 0.5, bgcolor: "action.selected", color: "text.primary", display: "flex", flexDirection: "column", justifyContent: "space-between", fontSize: "0.6875rem", lineHeight: 1.3 }}
    >
      <AdsClickRoundedIcon color="primary" sx={{ fontSize: 18 }} />
      <Box component="span" dir="ltr" sx={{ ...line, fontWeight: 700 }}>{what}</Box>
      {says !== "" && <Box component="span" dir="auto" sx={line}>{says}</Box>}
      <Box component="span" dir="ltr" sx={{ ...line, color: "text.secondary" }}>{where}</Box>
    </Box>
  );
}

/** Choosing in the page, as icons of the composer's row (the panel is narrow): an element, or an area to take a picture of. */
export function PageActions({ tools, disabled, testId }: { tools: PageTools; disabled: boolean; testId: string }) {
  const { t } = useTranslation();
  const off = disabled || tools.choosing !== null;
  return (
    <>
      <IconAction label={t("playgrounds.chat.page.pick")} onClick={tools.pick} disabled={off} color="primary" testId={`${testId}-pick`}>
        <AdsClickRoundedIcon fontSize="small" />
      </IconAction>
      <IconAction label={t("playgrounds.chat.page.picture")} onClick={tools.takePicture} disabled={off} color="primary" testId={`${testId}-picture`}>
        <ScreenshotMonitorRoundedIcon fontSize="small" />
      </IconAction>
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
