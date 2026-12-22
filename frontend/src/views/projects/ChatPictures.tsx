import { useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Typography from "@mui/material/Typography";
import BrokenImageRoundedIcon from "@mui/icons-material/BrokenImageRounded";
import CloseRoundedIcon from "@mui/icons-material/CloseRounded";

import { API_BASE_URL } from "../../api/client";
import type { ChatFile } from "../../api/types";
import { BaseDialog } from "../../design-system/components/dialogs";
import { IconAction } from "../../design-system/components/toolbars";
import type { PendingPicture } from "./chatPictures";

const LIST_SX = { listStyle: "none", m: 0, p: 0, display: "flex", flexWrap: "wrap", gap: 1 } as const;
const FRAME_SX = { border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden", bgcolor: "background.paper" } as const;

/** The side of an attachment's tile in the composer, px. */
export const TILE_PX = 72;

/** Something other than a picture among the composer's attachments: what its tile holds (`TILE_PX` square), and its Remove. */
export type Attachment = { id: string; tile: ReactNode; remove: string; onRemove: () => void; testId: string };

/** What goes with the message, before it is sent: `first` (in the extension's panel, the element picked in the page),
 * then the pictures, a tile each with its Remove. Focus goes on to the next one's when one is removed, and to where
 * `onEmptied` puts it after the last. */
export function PendingAttachments({ first, pictures, onRemove, onEmptied, testId }: {
  first?: Attachment | null; pictures: PendingPicture[]; onRemove: (picture: PendingPicture) => void; onEmptied: () => void; testId: string;
}) {
  const { t } = useTranslation();
  const list = useRef<HTMLUListElement>(null);
  const items: Attachment[] = [
    ...(first == null ? [] : [first]),
    ...pictures.map((picture, index) => ({
      id: String(picture.id),
      tile: <Box component="img" src={picture.url} alt={t("playgrounds.chat.pictures.alt", { n: index + 1, name: picture.file.name })} sx={{ width: TILE_PX, height: TILE_PX, objectFit: "cover", display: "block" }} />,
      remove: t("playgrounds.chat.pictures.remove", { n: index + 1, name: picture.file.name }),
      onRemove: () => onRemove(picture),
      testId: `${testId}-remove-${index}`,
    })),
  ];
  if (items.length === 0) return null;
  const remove = (index: number) => {
    const buttons = list.current?.querySelectorAll("button") ?? [];
    const next = buttons[index + 1] ?? buttons[index - 1];
    if (next === undefined) onEmptied();
    else next.focus();
    items[index].onRemove();
  };
  return (
    <Box component="ul" ref={list} aria-label={t(first == null ? "playgrounds.chat.pictures.pending" : "playgrounds.chat.page.attached")} sx={LIST_SX} data-testid={testId}>
      {items.map(({ id, tile, remove: label, testId: removeId }, index) => (
        <Box component="li" key={id} sx={{ ...FRAME_SX, display: "flex", alignItems: "flex-start" }}>
          {tile}
          <IconAction label={label} onClick={() => remove(index)} testId={removeId}>
            <CloseRoundedIcon fontSize="small" />
          </IconAction>
        </Box>
      ))}
    </Box>
  );
}

/** The pictures sent with a turn's message: thumbnails, each opening larger in a dialog. One whose bytes this machine
 * doesn't have (an instance's copy of the chat) says so in its place. */
export function TurnPictures({ files, testId }: { files: ChatFile[]; testId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<ChatFile | null>(null);
  // Bytes that went, or never came, since the chat was read.
  const [failed, setFailed] = useState<ReadonlySet<number>>(new Set());
  if (files.length === 0) return null;
  const src = (file: ChatFile) => `${API_BASE_URL}${file.url}`;
  return (
    <>
      <Box component="ul" aria-label={t("playgrounds.chat.pictures.sent")} sx={LIST_SX} data-testid={testId}>
        {files.map((file, index) => (
          <Box component="li" key={file.id}>
            {file.missing || failed.has(file.id) ? (
              <Box sx={{ ...FRAME_SX, borderStyle: "dashed", color: "text.secondary", minHeight: 96, maxWidth: 220, p: 1, display: "flex", alignItems: "center", gap: 1 }} data-testid={`${testId}-missing-${file.id}`}>
                <BrokenImageRoundedIcon fontSize="small" />
                <Box sx={{ minWidth: 0 }}>
                  <Typography variant="caption" component="p" dir="auto" noWrap sx={{ m: 0 }}>{file.name}</Typography>
                  <Typography variant="caption" component="p" sx={{ m: 0 }}>{t("playgrounds.chat.pictures.missing")}</Typography>
                </Box>
              </Box>
            ) : (
              <ButtonBase
                onClick={() => setOpen(file)}
                aria-label={t("playgrounds.chat.pictures.open", { n: index + 1, name: file.name })}
                sx={(theme) => ({ ...FRAME_SX, display: "block", "&:focus-visible": { ...theme.mixins.focusRing } })}
                data-testid={`${testId}-open-${file.id}`}
              >
                <Box
                  component="img" src={src(file)} alt="" loading="lazy"
                  onError={() => setFailed((before) => new Set(before).add(file.id))}
                  sx={{ width: 128, height: 96, objectFit: "cover", display: "block" }}
                />
              </ButtonBase>
            )}
          </Box>
        ))}
      </Box>
      <BaseDialog
        open={open !== null}
        onClose={() => setOpen(null)}
        title={<span dir="auto">{open?.name ?? ""}</span>}
        width="full"
        actions={<Button onClick={() => setOpen(null)} data-testid={`${testId}-close`}>{t("playgrounds.chat.pictures.close")}</Button>}
        testId={`${testId}-dialog`}
      >
        {open !== null && <Box component="img" src={src(open)} alt={open.name} sx={{ maxWidth: "100%", height: "auto", display: "block", mx: "auto" }} />}
      </BaseDialog>
    </>
  );
}
