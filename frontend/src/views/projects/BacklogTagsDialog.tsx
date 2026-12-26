import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import DeleteOutlineRoundedIcon from "@mui/icons-material/DeleteOutlineRounded";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import MergeTypeRoundedIcon from "@mui/icons-material/MergeTypeRounded";

import { addBacklogTag, mergeBacklogTag, removeBacklogTag, renameBacklogTag, type BacklogTag, type BacklogTagList } from "../../api/backlog";
import { refusalText } from "../../api/client";
import { BaseDialog } from "../../design-system/components/dialogs";
import { InlineAlert } from "../../design-system/components/feedback";
import { SelectField, TextInputField } from "../../design-system/components/forms";
import { IconAction } from "../../design-system/components/toolbars";

type Props = {
  slug: string;
  tags: BacklogTag[];
  /** The list changed: as it is now, and what became of a tag (`from` renamed or merged `to` another; removed: null). */
  onChanged: (tags: BacklogTag[], moved?: { from: string; to: string | null }) => void;
  onClose: () => void;
  testId?: string;
};

type Change = { tag: string; kind: "rename" | "merge" | "remove"; value: string };

/** As the server writes a tag (`core.backlog_tags.name_of`): what a renamed one is called in the page's address. */
const written = (name: string) => name.trim().toLowerCase().replace(/[\s_]+/g, "-");

/**
 * **The project's tags** (backlog 1020, staff's): one short list, so a new one is made here on purpose; each is renamed,
 * merged into another or removed, on every item that has it. One change is open at a time, in its own row.
 */
export default function BacklogTagsDialog({ slug, tags, onChanged, onClose, testId = "backlog-tags-dialog" }: Props) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [change, setChange] = useState<Change | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The row's own field takes the focus as it opens: its button was pressed to type in it.
  const renaming = change?.kind === "rename" ? change.tag : null;
  useEffect(() => {
    if (renaming !== null) document.getElementById(`${testId}-rename-to`)?.focus();
  }, [renaming, testId]);

  const send = (call: () => Promise<BacklogTagList>, moved?: { from: string; to: string | null }) => {
    setBusy(true);
    setError(null);
    call().then(
      (list) => {
        setName("");
        setChange(null);
        onChanged(list.tags, moved);
      },
      (cause: unknown) => setError(refusalText(cause)),
    ).finally(() => setBusy(false));
  };
  const add = (event: FormEvent) => {
    event.preventDefault();
    if (name.trim() !== "" && !busy) send(() => addBacklogTag(slug, name));
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    if (change === null || busy || (change.kind !== "remove" && change.value.trim() === "")) return;
    const { tag, kind, value } = change;
    if (kind === "rename") send(() => renameBacklogTag(slug, tag, value), { from: tag, to: written(value) });
    else if (kind === "merge") send(() => mergeBacklogTag(slug, tag, value), { from: tag, to: value });
    else send(() => removeBacklogTag(slug, tag), { from: tag, to: null });
  };
  const start = (tag: string, kind: Change["kind"]) => {
    setError(null);
    setChange({ tag, kind, value: kind === "rename" ? tag : "" });
  };

  return (
    <BaseDialog open onClose={onClose} title={t("backlog.tags.title")} width="sm" testId={testId}
      actions={<Button onClick={onClose} data-testid={`${testId}-close`}>{t("backlog.close")}</Button>}>
      <Stack sx={{ gap: 2 }}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>{t("backlog.tags.intro")}</Typography>
        <Stack component="form" direction="row" onSubmit={add} sx={{ gap: 1, alignItems: "center", pt: 0.5 }}>
          <Box sx={{ flexGrow: 1 }}>
            <TextInputField label={t("backlog.tags.new")} value={name} onChange={setName} dir="auto" testId={`${testId}-name`} />
          </Box>
          <Button type="submit" variant="outlined" disabled={busy || name.trim() === ""} data-testid={`${testId}-add`}>{t("backlog.tags.add")}</Button>
        </Stack>
        {error !== null && (
          <InlineAlert severity="error" title={t("backlog.refused")} testId={`${testId}-refused`}><span dir="auto">{error}</span></InlineAlert>
        )}
        {tags.length === 0 && <Typography variant="body2" data-testid={`${testId}-empty`}>{t("backlog.tags.empty")}</Typography>}
        <Stack component="ul" sx={{ m: 0, p: 0, listStyle: "none" }} aria-label={t("backlog.tags.title")}>
          {tags.map((tag) => {
            const id = `${testId}-${tag.name}`;
            const open = change?.tag === tag.name ? change : null;
            return (
              <Box component="li" key={tag.name} data-testid={id} sx={{ py: 0.5, borderTop: 1, borderColor: "divider" }}>
                <Stack direction="row" sx={{ alignItems: "center", gap: 1 }}>
                  <Typography variant="body2" sx={{ fontWeight: 600, overflowWrap: "anywhere" }}><bdi>{tag.name}</bdi></Typography>
                  <Typography variant="body2" sx={{ color: "text.secondary", flexGrow: 1 }}>{t("backlog.tags.counts", { open: tag.open, total: tag.total })}</Typography>
                  <IconAction label={t("backlog.tags.rename", { tag: tag.name })} disabled={busy} onClick={() => start(tag.name, "rename")} testId={`${id}-rename`}>
                    <EditOutlinedIcon fontSize="small" />
                  </IconAction>
                  <IconAction label={t("backlog.tags.merge", { tag: tag.name })} disabled={busy || tags.length < 2} onClick={() => start(tag.name, "merge")} testId={`${id}-merge`}>
                    <MergeTypeRoundedIcon fontSize="small" />
                  </IconAction>
                  <IconAction label={t("backlog.tags.remove", { tag: tag.name })} disabled={busy} onClick={() => start(tag.name, "remove")} testId={`${id}-remove`}>
                    <DeleteOutlineRoundedIcon fontSize="small" />
                  </IconAction>
                </Stack>
                {open !== null && (
                  <Stack component="form" direction="row" onSubmit={save} sx={{ gap: 1, alignItems: "center", flexWrap: "wrap", py: 1 }} data-testid={`${id}-change`}>
                    <Box sx={{ flex: "1 1 200px" }}>
                      {open.kind === "rename" && (
                        <TextInputField label={t("backlog.tags.newName")} value={open.value} onChange={(value) => setChange({ ...open, value })} dir="auto" id={`${testId}-rename-to`} testId={`${id}-value`} />
                      )}
                      {open.kind === "merge" && (
                        <SelectField label={t("backlog.tags.into")} value={open.value} onChange={(value) => setChange({ ...open, value })} fullWidth optionDir="auto"
                          options={tags.filter((other) => other.name !== tag.name).map((other) => ({ value: other.name, label: other.name }))} testId={`${id}-value`} />
                      )}
                      {open.kind === "remove" && <Typography variant="body2">{t("backlog.tags.removeSure", { count: tag.total })}</Typography>}
                    </Box>
                    <Button type="submit" size="small" variant="contained" color={open.kind === "remove" ? "error" : "primary"}
                      disabled={busy || (open.kind !== "remove" && open.value.trim() === "")} data-testid={`${id}-save`}>
                      {t(`backlog.tags.do.${open.kind}`)}
                    </Button>
                    <Button size="small" onClick={() => setChange(null)} disabled={busy}>{t("register.cancel")}</Button>
                  </Stack>
                )}
              </Box>
            );
          })}
        </Stack>
      </Stack>
    </BaseDialog>
  );
}
