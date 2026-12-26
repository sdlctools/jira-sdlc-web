import type { ReactNode } from "react";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import { useTheme } from "@mui/material/styles";
import CheckBoxOutlineBlankRoundedIcon from "@mui/icons-material/CheckBoxOutlineBlankRounded";
import CheckBoxRoundedIcon from "@mui/icons-material/CheckBoxRounded";

import type { VisibleLabel } from "../../a11y";
import { linkProps, type LinkTarget } from "../../link";

/** One entry: an action, or a place to go. */
export type AnchoredMenuEntry = {
  id: string;
  label: VisibleLabel;
  icon?: ReactNode;
  onClick?: () => void;
  /** Go somewhere — a real link, so a middle click opens a tab. */
  link?: LinkTarget;
  /** The entry for where the reader already is. */
  selected?: boolean;
  /**
   * The entry is a check, on or off: a `menuitemcheckbox` with a box before its
   * words. Choosing it leaves the menu open, so several are ticked in one visit.
   * Absent, an ordinary entry.
   */
  checked?: boolean;
  disabled?: boolean;
};

export type AnchoredMenuProps = {
  /** The button it hangs from; `null` is closed. */
  anchorEl: HTMLElement | null;
  onClose: () => void;
  entries: readonly AnchoredMenuEntry[];
  /** The menu's test id; each entry is `<testId>-<id>`. */
  testId: string;
  /**
   * The prefix of the entries' test ids, for a screen whose tests named them
   * after the button the menu hangs from.
   * Absent, the menu's own `testId`.
   */
  entryTestIdPrefix?: string;
};

/**
 * **A menu hanging from a button** — a record's "more" menu:
 * under its anchor, aligned to the anchor's inline end, entries that are
 * actions or real links, the current one marked. Choosing an entry closes it,
 * unless the entry is a check (`checked`).
 */
function AnchoredMenu({ anchorEl, onClose, entries, testId, entryTestIdPrefix = testId }: AnchoredMenuProps) {
  const { direction } = useTheme();
  // Popover places by the page's sides, so the inline end is picked here.
  const end = direction === "rtl" ? "left" : "right";
  return (
    <Menu
      open={anchorEl !== null}
      anchorEl={anchorEl}
      onClose={onClose}
      anchorOrigin={{ vertical: "bottom", horizontal: end }}
      transformOrigin={{ vertical: "top", horizontal: end }}
      dir={direction}
      data-testid={testId}
    >
      {entries.map((entry) => (
        <MenuItem
          key={entry.id}
          selected={entry.selected}
          disabled={entry.disabled}
          role={entry.checked === undefined ? undefined : "menuitemcheckbox"}
          aria-checked={entry.checked}
          aria-current={entry.selected === true ? "page" : undefined}
          data-testid={`${entryTestIdPrefix}-${entry.id}`}
          onClick={() => {
            if (entry.checked === undefined) onClose();
            entry.onClick?.();
          }}
          {...linkProps(entry.link)}
        >
          {entry.checked !== undefined && (
            <ListItemIcon>
              {entry.checked ? <CheckBoxRoundedIcon fontSize="small" color="primary" /> : <CheckBoxOutlineBlankRoundedIcon fontSize="small" />}
            </ListItemIcon>
          )}
          {entry.icon !== undefined && <ListItemIcon>{entry.icon}</ListItemIcon>}
          <ListItemText>{entry.label}</ListItemText>
        </MenuItem>
      ))}
    </Menu>
  );
}

export default AnchoredMenu;
