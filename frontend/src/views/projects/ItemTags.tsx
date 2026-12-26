import { useState } from "react";
import { useTranslation } from "react-i18next";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CancelRoundedIcon from "@mui/icons-material/CancelRounded";
import NewLabelOutlinedIcon from "@mui/icons-material/NewLabelOutlined";

import { editBacklogItem, type BacklogItem, type BacklogItemDetail, type BacklogTag } from "../../api/backlog";
import { refusalText } from "../../api/client";
import { useSnackbar } from "../../design-system/components/feedback";
import { AnchoredMenu } from "../../design-system/components/menus";
import { IconAction } from "../../design-system/components/toolbars";

type Props = {
  slug: string;
  item: Pick<BacklogItem, "id" | "title" | "tags">;
  /** The project's list: what an item can take. */
  tags: BacklogTag[];
  /** Whoever may add an item tags it: staff, here. */
  staff: boolean;
  /** A tag was put on or taken off: the item as the server has it now. */
  onChanged: (item: BacklogItemDetail) => void;
  /** Open the project's list of tags. */
  onManage: () => void;
  /** Each chip takes its own tag off (the item's panel); absent, the menu alone does (a row, where a click opens the item). */
  removable?: boolean;
  testId: string;
};

/**
 * **A backlog item's tags** (backlog 1020), on its row and in its panel: a chip each, and for staff a menu of the project's
 * tags, each ticked on or off (it stays open for several, disabled while one is saved). A click in it never reaches
 * the row.
 */
export default function ItemTags({ slug, item, tags, staff, onChanged, onManage, removable = false, testId }: Props) {
  const { t } = useTranslation();
  const snackbar = useSnackbar();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (tag: string) => {
    if (busy) return;
    setBusy(true);
    editBacklogItem(slug, item.id, item.tags.includes(tag) ? { remove_tags: [tag] } : { add_tags: [tag] })
      .then(onChanged, (cause: unknown) => snackbar.show({ message: <span dir="auto">{refusalText(cause)}</span>, severity: "error" }))
      .finally(() => setBusy(false));
  };
  return (
    <Box component="span" onClick={(event) => event.stopPropagation()} data-testid={testId}
      sx={{ display: "inline-flex", flexWrap: "wrap", alignItems: "center", verticalAlign: "middle", gap: 0.5 }}>
      {item.tags.map((tag) => (
        <Chip key={tag} size="small" variant="outlined" label={<bdi>{tag}</bdi>} disabled={removable && busy}
          onDelete={removable && staff ? () => toggle(tag) : undefined}
          deleteIcon={<CancelRoundedIcon titleAccess={t("backlog.tags.takeOff", { tag })} />}
          data-testid={`${testId}-${tag}`} />
      ))}
      {staff && (
        <IconAction label={t("backlog.tags.edit", { title: item.title })} onClick={(event) => setAnchor(event.currentTarget)}
          popupOpen={anchor !== null} testId={`${testId}-edit`}>
          <NewLabelOutlinedIcon fontSize="small" />
        </IconAction>
      )}
      {anchor !== null && (
        <AnchoredMenu
          anchorEl={anchor}
          onClose={() => setAnchor(null)}
          entries={[
            ...tags.map((tag) => ({ id: `tag-${tag.name}`, label: <bdi>{tag.name}</bdi>, checked: item.tags.includes(tag.name), disabled: busy, onClick: () => toggle(tag.name) })),
            { id: "manage", label: t("backlog.tags.change"), onClick: onManage },
          ]}
          testId={`${testId}-menu`}
        />
      )}
    </Box>
  );
}
