import type { SvgIconComponent } from "@mui/icons-material";
import type { NavCountId } from "./navCounts";
import { navItemsInFolder } from "./navItems";
import { navFolders } from "./navFolders";

/**
 * The navigation as a tree the sidebar renders: a node per folder, holding its
 * sub-folder nodes (folders first) and then a node per screen that names it.
 * Any depth — `navFolders` in `navFolders.ts` decides.
 */
export type NavTreeNode = {
  kind: "folder" | "screen";
  /** Folder id for a folder node; the route path for a screen node. */
  id: string;
  /** i18n key. */
  labelKey: string;
  icon: SvgIconComponent;
  /** The route, screen nodes only. */
  to?: string;
  /** The count shown beside a screen's name (`NavItem.count`). */
  count?: NavCountId;
  children?: NavTreeNode[];
  /** Carried from a single-entry folder, for the top-level fold. */
  singleEntry?: boolean;
  /** Carried from a folder pinned to the sidebar's foot (`NavFolder.pinToBottom`). */
  pinToBottom?: boolean;
  /** Carried from a folder never folded into its one screen (`NavFolder.keepFolder`). */
  keepFolder?: boolean;
};

/** A screen somewhere under a folder, with the sub-folders on the way to it (outermost first). */
export type NavScreenUnder = { screen: NavTreeNode; trail: readonly NavTreeNode[] };

/** Every screen under `node`, in the tree's order — what a collapsed sidebar lists for a folder. */
export const screensUnder = (node: NavTreeNode, trail: readonly NavTreeNode[] = []): NavScreenUnder[] =>
  (node.children ?? []).flatMap((child) =>
    child.kind === "screen" ? [{ screen: child, trail }] : screensUnder(child, [...trail, child]),
  );

/**
 * What the builder needs of a folder and of a screen. Structural, and generic
 * in the id, so a test fixture can nest ids of its own.
 */
type FolderLike<Id extends string> = {
  id: Id;
  labelKey: string;
  icon: SvgIconComponent;
  children?: readonly FolderLike<Id>[];
  singleEntry?: boolean;
  pinToBottom?: boolean;
  keepFolder?: boolean;
};

type ScreenLike = { to: string; labelKey: string; icon: SvgIconComponent; count?: NavCountId };

/**
 * Pure builder — folders in, tree out, with sub-folders ordered before the
 * screens of the same folder at every level.
 */
export const buildNavTree = <Id extends string>(
  folders: readonly FolderLike<Id>[],
  screensOf: (folder: Id) => readonly ScreenLike[],
): NavTreeNode[] =>
  folders.map((folder) => ({
    kind: "folder",
    id: folder.id,
    labelKey: folder.labelKey,
    icon: folder.icon,
    ...(folder.singleEntry ? { singleEntry: true } : {}),
    ...(folder.pinToBottom ? { pinToBottom: true } : {}),
    ...(folder.keepFolder ? { keepFolder: true } : {}),
    children: [
      ...buildNavTree(folder.children ?? [], screensOf),
      ...screensOf(folder.id).map((item) => ({
        kind: "screen" as const,
        id: item.to,
        labelKey: item.labelKey,
        icon: item.icon,
        to: item.to,
        ...(item.count !== undefined ? { count: item.count } : {}),
      })),
    ],
  }));

/**
 * Fold a redundant sub-folder into its one screen: a folder holding one
 * screen and nothing else is a second click and a second copy of the name.
 * The rule is exactly "one child, and it is a screen", unless the folder is
 * marked `keepFolder`. Applied **below the top level only**; the top level is
 * folded by `foldSingleEntryFolders` alone, so every level is folded by
 * exactly one of the two.
 */
const collapseLeafCategory = (node: NavTreeNode): NavTreeNode => {
  if (node.kind !== "folder") return node;
  const children = (node.children ?? []).map(collapseLeafCategory);
  return children.length === 1 && children[0].kind === "screen" && !node.keepFolder
    ? children[0]
    : { ...node, children };
};

/** The built tree with every redundant sub-folder folded away. */
export const collapseLeafCategories = (tree: NavTreeNode[]): NavTreeNode[] =>
  tree.map((folder) =>
    folder.kind === "folder"
      ? { ...folder, children: (folder.children ?? []).map(collapseLeafCategory) }
      : folder,
  );

/**
 * Fold a **single-entry** top-level folder into its one screen, under the
 * folder's own name and icon: one clickable row navigating to the screen's
 * route. A `singleEntry` folder of any other shape (two screens, or a
 * sub-folder) stays a folder and the flag sits inert.
 */
export const foldSingleEntryFolders = (tree: NavTreeNode[]): NavTreeNode[] =>
  tree.map((node) => {
    if (node.kind !== "folder" || !node.singleEntry) return node;
    const [only] = node.children ?? [];
    return node.children?.length === 1 && only.kind === "screen" && only.to !== undefined
      ? { kind: "screen", id: only.to, labelKey: node.labelKey, icon: node.icon, to: only.to }
      : node;
  });

/** Build the tree fresh from the registries. Cheap — a handful of nodes. */
export const navTree = (): NavTreeNode[] =>
  collapseLeafCategories(foldSingleEntryFolders(buildNavTree(navFolders(), navItemsInFolder)));

/** The nodes from a root down to the first node `match` accepts (depth-first), or `undefined`. */
const pathTo = (tree: readonly NavTreeNode[], match: (node: NavTreeNode) => boolean): NavTreeNode[] | undefined => {
  for (const node of tree) {
    if (match(node)) return [node];
    const below = pathTo(node.children ?? [], match);
    if (below !== undefined) return [node, ...below];
  }
  return undefined;
};

/**
 * The folder ids from the top of the tree down to the screen at `to`, in order
 * — the chain the sidebar expands so the active screen is never hidden. Empty
 * for a path that is not a screen, and for one folded to the top level, which
 * has no folder ancestors to open.
 */
export const folderPath = (to: string, tree: NavTreeNode[] = navTree()): string[] =>
  (pathTo(tree, (node) => node.kind === "screen" && node.to === to) ?? [])
    .filter((node) => node.kind === "folder")
    .map((node) => node.id);

/**
 * The folder ids from the top of the tree down to the folder `id` itself,
 * inclusive — what the sidebar opens when a folder is clicked: opening a
 * sub-folder has to open the folders it lives in. Empty for an id that is not
 * a folder in this tree.
 */
export const folderChain = (id: string, tree: NavTreeNode[] = navTree()): string[] =>
  (pathTo(tree, (node) => node.kind === "folder" && node.id === id) ?? []).map((node) => node.id);
