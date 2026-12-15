import { useMemo, useState } from "react";
import Tooltip from "@mui/material/Tooltip";
import { useTheme } from "@mui/material/styles";
import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Collapse from "@mui/material/Collapse";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import ExpandLessRounded from "@mui/icons-material/ExpandLessRounded";
import ExpandMoreRounded from "@mui/icons-material/ExpandMoreRounded";
import KeyboardDoubleArrowLeftRounded from "@mui/icons-material/KeyboardDoubleArrowLeftRounded";
import { Link as RouterLink, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import { AnchoredMenu } from "../../design-system/components/menus";
import { useNavCounts, type NavCounts } from "./navCounts";
import { folderChain, folderPath, navTree, screensUnder, type NavTreeNode } from "./navTree";

/** Nesting step, in theme spacing units, plus the row's own base padding. */
const indentOf = (depth: number) => 2 + depth * 2;

type RowProps = {
  node: NavTreeNode;
  depth: number;
  /** Is this folder open? Only the one open chain is. */
  expanded: (id: string) => boolean;
  pathname: string;
  onToggle: (id: string) => void;
  counts: NavCounts;
};

/** A screen's count when there is one to show (more than 0), and its row's accessible name with it. */
const countOf = (node: NavTreeNode, counts: NavCounts): number | null => {
  const count = node.count === undefined ? null : counts[node.count];
  return count !== null && count > 0 ? count : null;
};

/**
 * A row's count when there is one to show (more than 0) and its accessible name with it. A folder's, on the rail, is
 * the sum of its screens' (its menu names each).
 */
function useCountOf(node: NavTreeNode, counts: NavCounts) {
  const { t } = useTranslation();
  const label = t(node.labelKey);
  if (node.kind === "folder") {
    const total = screensUnder(node).reduce((sum, { screen }) => sum + (countOf(screen, counts) ?? 0), 0);
    return { label, count: total > 0 ? total : null, name: total > 0 ? t("nav.counts.folder", { label, count: total }) : label };
  }
  const count = countOf(node, counts);
  return { label, count, name: count === null ? label : t(`nav.counts.${node.count}`, { label, count }) };
}

/** One row, plus — for a folder — its collapsible body, recursively. */
function TreeRow({ node, depth, expanded, pathname, onToggle, counts }: RowProps) {
  const Icon = node.icon;
  const { label, count, name } = useCountOf(node, counts);
  /*
    A logical inset, so depth reads as "further from the start of the line" in
    both directions: under RTL the sidebar sits on the right and the tree has to
    indent leftwards, which `paddingLeft` would not do.
  */
  const paddingInlineStart = indentOf(depth);

  if (node.kind === "screen") {
    // Exact match rather than a prefix test: a `startsWith` check would light up
    // a screen on every route nested under its path (and "/" on all of them).
    const isActive = pathname === node.to;

    return (
      <ListItem disablePadding sx={{ mb: 0.5 }}>
        <ListItemButton
          component={RouterLink}
          to={node.to ?? ""}
          selected={isActive}
          aria-current={isActive ? "page" : undefined}
          aria-label={count === null ? undefined : name}
          sx={{ gap: 1, paddingInlineStart }}
        >
          <ListItemIcon
            sx={{
              minWidth: 0,
              color: isActive ? "primary.main" : "text.secondary",
            }}
          >
            <Icon fontSize="small" />
          </ListItemIcon>
          <ListItemText
            primary={label}
            slotProps={{
              primary: {
                sx: {
                  fontWeight: isActive ? 700 : 500,
                  color: isActive ? "text.primary" : "text.secondary",
                },
              },
            }}
          />
          {count !== null && (
            <Box
              component="span"
              aria-hidden
              data-testid={`layout-nav-count-${node.count}`}
              sx={{
                minWidth: 20,
                px: 0.75,
                borderRadius: 10,
                bgcolor: "primary.main",
                color: "primary.contrastText",
                fontSize: "0.75rem",
                fontWeight: 700,
                lineHeight: "20px",
                textAlign: "center",
              }}
            >
              {count}
            </Box>
          )}
        </ListItemButton>
      </ListItem>
    );
  }

  const open = expanded(node.id);

  return (
    <ListItem disablePadding sx={{ mb: 0.5, display: "block" }}>
      {/*
        A folder is a toggle, not a destination: it carries `aria-expanded` and
        deliberately stays out of the accessible link count, which belongs to
        the screens.
      */}
      <ListItemButton
        onClick={() => onToggle(node.id)}
        aria-expanded={open}
        sx={{ gap: 1, paddingInlineStart }}
      >
        <ListItemIcon sx={{ minWidth: 0, color: "text.secondary" }}>
          <Icon fontSize="small" />
        </ListItemIcon>
        <ListItemText
          primary={label}
          slotProps={{
            primary: { sx: { fontWeight: 700, color: "text.primary" } },
          }}
        />
        {open ? (
          <ExpandLessRounded fontSize="small" sx={{ color: "text.secondary" }} />
        ) : (
          <ExpandMoreRounded fontSize="small" sx={{ color: "text.secondary" }} />
        )}
      </ListItemButton>

      {/*
        The folder's rows are a list of their own, nested in its item:
        a `ul` in the `li`, so the sidebar is a valid list at every depth and a
        screen reader counts each level's items (axe `listitem`).
      */}
      <Collapse in={open} unmountOnExit>
        <List disablePadding dense>
          {(node.children ?? []).map((child) => (
            <TreeRow
              key={`${child.kind}:${child.id}`}
              node={child}
              depth={depth + 1}
              expanded={expanded}
              pathname={pathname}
              onToggle={onToggle}
              counts={counts}
            />
          ))}
        </List>
      </Collapse>
    </ListItem>
  );
}

/**
 * One top-level entry of the collapsed sidebar: its icon alone, named by a
 * tooltip. A screen is a link; a folder opens a menu of every screen under
 * it, each named with the sub-folders on the way ("Reports / Monthly"), and
 * shows as current while the reader is on one of them.
 */
function RailRow({ node, pathname, counts }: { node: NavTreeNode; pathname: string; counts: NavCounts }) {
  const { t } = useTranslation();
  const theme = useTheme();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const Icon = node.icon;
  const { count, name } = useCountOf(node, counts);
  const screens = node.kind === "folder" ? screensUnder(node) : [];
  const isActive = node.kind === "screen" ? pathname === node.to : screens.some(({ screen }) => screen.to === pathname);
  // Beside the rail, towards the body: the rail is at the inline start.
  const placement = theme.direction === "rtl" ? "left" : "right";
  const buttonSx = { justifyContent: "center", px: 0, minHeight: 36, borderRadius: 1 };
  const icon = (
    <ListItemIcon sx={{ minWidth: 0, color: isActive ? "primary.main" : "text.secondary" }}>
      {count === null ? <Icon fontSize="small" /> : (
        <Badge badgeContent={count} max={99} color="primary" data-testid={`layout-nav-count-${node.count}`}>
          <Icon fontSize="small" />
        </Badge>
      )}
    </ListItemIcon>
  );

  return (
    <ListItem disablePadding sx={{ mb: 0.5 }}>
      <Tooltip title={anchor === null ? name : ""} placement={placement}>
        {node.kind === "screen" ? (
          <ListItemButton
            component={RouterLink}
            to={node.to ?? ""}
            selected={isActive}
            aria-current={isActive ? "page" : undefined}
            aria-label={name}
            sx={buttonSx}
          >
            {icon}
          </ListItemButton>
        ) : (
          <ListItemButton
            onClick={(event) => setAnchor(event.currentTarget)}
            selected={isActive}
            aria-label={name}
            aria-haspopup="menu"
            aria-expanded={anchor !== null}
            sx={buttonSx}
          >
            {icon}
          </ListItemButton>
        )}
      </Tooltip>
      {node.kind === "folder" && (
        <AnchoredMenu
          anchorEl={anchor}
          onClose={() => setAnchor(null)}
          testId={`layout-sidebar-rail-menu-${node.id}`}
          entries={screens.map(({ screen, trail }) => ({
            id: screen.id,
            label: [...trail.map((folder) => t(folder.labelKey)), countOf(screen, counts) === null ? t(screen.labelKey)
              : t(`nav.counts.${screen.count}`, { label: t(screen.labelKey), count: countOf(screen, counts) })].join(" / "),
            link: { component: RouterLink, to: screen.to ?? "" },
            selected: screen.to === pathname,
          }))}
        />
      )}
    </ListItem>
  );
}

/**
 * The navigation as a folder tree: folder rows that expand to their sub-folders
 * and screens, screen rows that link to their route and mark themselves the
 * current page. **One chain is open at a time** — the ancestors of the active
 * screen — so the tree stays as short as the reader's place in it, and opening
 * a folder under a different parent shuts the one that was open. Nothing is
 * persisted: the open chain follows the route, and is re-derived on every
 * mount. `tree` is injectable so tests can exercise deeper nesting than the
 * shipped tree.
 *
 * **Collapsed**, it is a rail: each top-level entry's icon (`RailRow`), the
 * same two regions, the same landmark.
 */
function SidebarLinks({ tree: given, collapsed }: { tree?: NavTreeNode[]; collapsed: boolean }) {
  const { pathname } = useLocation();
  const { t } = useTranslation();
  const counts = useNavCounts();

  /*
    `navTree()` is a walk over a few dozen nodes; memoising it keeps the
    identity stable — the open-chain state below is seeded from it.
  */
  const tree = useMemo(() => given ?? navTree(), [given]);

  /*
    The single open chain, top down — the ancestors of one folder, never two
    branches at once. A chain rather than a set because a sub-folder cannot be
    open inside a shut parent, and a chain rather than a lone id because
    "collapse the others" has to spare the folders this one lives in.
  */
  const [openPath, setOpenPath] = useState<string[]>(() =>
    folderPath(pathname, tree),
  );
  const [seenPathname, setSeenPathname] = useState(pathname);

  /*
    Follow the route: the screen navigated to is what decides which chain is
    open, so arriving under a different parent shuts the previous one. Adjusted
    during render against the previous pathname — React's own answer to "reset
    state when a value changes", and unlike an effect it renders once rather
    than painting the old chain and then correcting it.

    A path that is no screen in the tree (the landing page, an item's own
    page) has no chain of its own and leaves the open one alone, rather than
    shutting the sidebar under a reader who is still inside that section.
  */
  if (seenPathname !== pathname) {
    setSeenPathname(pathname);
    const ancestors = folderPath(pathname, tree);
    if (ancestors.length > 0 && ancestors.join("\n") !== openPath.join("\n")) {
      setOpenPath(ancestors);
    }
  }

  const expanded = (id: string) => openPath.includes(id);

  /*
    Opening a folder opens the chain down to it and nothing else; clicking the
    open one shuts it and its descendants by truncating the chain above it.
  */
  const toggle = (id: string) =>
    setOpenPath((prev) =>
      prev.includes(id) ? prev.slice(0, prev.indexOf(id)) : folderChain(id, tree),
    );

  const rowsOf = (nodes: NavTreeNode[]) =>
    nodes.map((node) =>
      collapsed ? (
        <RailRow key={`${node.kind}:${node.id}`} node={node} pathname={pathname} counts={counts} />
      ) : (
      <TreeRow
        key={`${node.kind}:${node.id}`}
        node={node}
        depth={0}
        expanded={expanded}
        pathname={pathname}
        onToggle={toggle}
        counts={counts}
      />
      ),
    );

  /*
    A folder pinned to the foot (Settings) is the app's own chrome, so it sits
    apart: the screens scroll in the region above, and the foot never scrolls
    away. Opening a pinned folder grows the foot upwards and shrinks the
    region above, so its screens are always in view. One `nav` landmark for
    both, and one open chain across them.
  */
  const main = tree.filter((node) => !node.pinToBottom);
  const pinned = tree.filter((node) => node.pinToBottom);

  return (
    <Box
      component="nav"
      aria-label={t("nav.ariaLabel")}
      sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}
    >
      <List dense sx={{ p: 0, flex: 1, minHeight: 0, overflowY: "auto" }}>
        {rowsOf(main)}
      </List>
      {pinned.length > 0 && (
        <>
          <Divider sx={{ my: 0.5 }} />
          <List
            dense
            data-testid="layout-sidebar-pinned"
            sx={{ p: 0, flexShrink: 0, maxHeight: "50%", overflowY: "auto" }}
          >
            {rowsOf(pinned)}
          </List>
        </>
      )}
    </Box>
  );
}

/**
 * **The sidebar's last row: collapse it, or widen it again.** `«` alone, at
 * the row's inline end — in line with the folders' expand arrows — pointing
 * at the edge the sidebar folds to; turned round on the rail (where it is
 * centred, as the rail's icons are) and mirrored with the page, so under RTL
 * it still points at that edge. A disclosure of the navigation above it
 * (`aria-expanded`), named by its tooltip.
 */
function CollapseToggle({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const theme = useTheme();
  const label = t(collapsed ? "shell.expandNav" : "shell.collapseNav");
  // Pointing left collapses in LTR; the rail and RTL each turn it round once.
  const flipped = collapsed !== (theme.direction === "rtl");
  return (
    <Box
      sx={{
        display: "flex",
        flexShrink: 0,
        justifyContent: collapsed ? "center" : "flex-end",
        // A folder row's arrow sits 16px in from the row's end; this button's own padding is 5px of that.
        paddingInlineEnd: collapsed ? 0 : "11px",
      }}
    >
      <Tooltip title={label} placement={collapsed ? (theme.direction === "rtl" ? "left" : "right") : "top"}>
        <IconButton
          size="small"
          onClick={onToggle}
          aria-expanded={!collapsed}
          aria-label={label}
          data-testid="layout-nav-toggle"
          sx={{ color: "text.secondary" }}
        >
          <KeyboardDoubleArrowLeftRounded fontSize="small" sx={{ transform: flipped ? "scaleX(-1)" : "none" }} />
        </IconButton>
      </Tooltip>
    </Box>
  );
}

type SideBarProps = {
  tree?: NavTreeNode[];
  /** Narrowed to a rail of icons. */
  collapsed?: boolean;
  /** Given, the sidebar ends in the control that collapses and widens it; absent (the drawer), it has none. */
  onToggleCollapsed?: () => void;
};

/*
  The rail is a plain box: its one landmark is the `nav` inside — a
  complementary `aside` around it would announce the sidebar twice.
*/
const SideBar = ({ tree, collapsed = false, onToggleCollapsed }: SideBarProps) => (
  <Box
    data-testid="layout-sidebar"
    data-collapsed={collapsed ? "" : undefined}
    sx={{
      p: 1,
      display: "flex",
      flexDirection: "column",
      flexGrow: 1,
      // The nav divides the height itself: the screens scroll, the pinned foot
      // stays (`SidebarLinks`).
      minHeight: 0,
      overflow: "hidden",
      bgcolor: "background.sunken",
      // A logical border, so it sits between the rail and the body in both
      // directions — under RTL the sidebar is on the right and this flips with
      // it, which `borderRight` would not.
      borderInlineEnd: "1px solid",
      borderColor: "divider",
    }}
  >
    <SidebarLinks tree={tree} collapsed={collapsed} />
    {onToggleCollapsed !== undefined && (
      <>
        <Divider sx={{ my: 0.5 }} />
        <CollapseToggle collapsed={collapsed} onToggle={onToggleCollapsed} />
      </>
    )}
  </Box>
);

export default SideBar;
