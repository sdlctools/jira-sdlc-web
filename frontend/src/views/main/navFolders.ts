import type { SvgIconComponent } from "@mui/icons-material";
import ConstructionRoundedIcon from "@mui/icons-material/ConstructionRounded";
import InfoRoundedIcon from "@mui/icons-material/InfoRounded";
import WidgetsRoundedIcon from "@mui/icons-material/WidgetsRounded";

/**
 * Folders are the groupings in the sidebar. Each screen names exactly one of
 * them in `NavItem.folder`; the folder itself is an id with a name and an
 * icon. Routes stay global — a folder is an organisational overlay over
 * `routes.tsx`, not a route of its own, so nothing here appears in a URL.
 *
 * `navFolders` is a **tree**: a folder can hold sub-folders and screens at the
 * same time, to any depth. Nesting one is a data edit here; the renderer in
 * `Sidebar.tsx` recurses and needs no change.
 *
 * To add a folder: place it in `navFolders` (nested or not), give it a
 * `labelKey` present in both `en.ts` and `he.ts`, and set `folder` on the
 * screens that join it.
 */
export type NavFolderId = string;

export type NavFolder = {
  id: NavFolderId;
  /** i18n key. */
  labelKey: string;
  icon: SvgIconComponent;
  /** Sub-folders. A folder may carry these *and* screens of its own. */
  children?: NavFolder[];
  /**
   * The folder is one destination, not a grouping: the top level renders its
   * single screen as one clickable row under the **folder's** own name and
   * icon, navigating straight to that screen — no expand toggle, one click
   * (`navTree.ts`, `foldSingleEntryFolders`).
   */
  singleEntry?: boolean;
  /**
   * The folder is the app's own chrome, not a place in it: a **top-level**
   * folder so marked renders in its own section at the sidebar's foot, under
   * a divider, apart from the screens above (`Sidebar.tsx`).
   */
  pinToBottom?: boolean;
  /** The folder stays a folder whatever it holds: a sub-folder with a single screen is otherwise drawn as that screen. */
  keepFolder?: boolean;
};

/**
 * The folder tree, top to bottom. **A function, not a constant**, so a
 * dev-only folder can be a spread gated on `import.meta.env.DEV`, evaluated
 * when the tree is asked for.
 */
export const navFolders = (): readonly NavFolder[] => [
  // The workspace: the overview, every issue, every project.
  {
    id: "workspace",
    labelKey: "nav.folders.workspace",
    icon: WidgetsRoundedIcon,
  },
  // A single-entry folder: drawn as one row, straight to its one screen.
  {
    id: "about",
    labelKey: "nav.folders.about",
    icon: InfoRoundedIcon,
    singleEntry: true,
  },
  // The Development section — dev-only: the design gallery (`routes.tsx`'s `devRoutes`).
  ...(import.meta.env.DEV
    ? [{ id: "development", labelKey: "nav.folders.development", icon: ConstructionRoundedIcon }]
    : []),
  // Settings is not here: it is the app's own chrome, an icon in the header (`Layout.tsx`).
];
