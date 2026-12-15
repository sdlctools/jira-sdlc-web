import type { SvgIconComponent } from "@mui/icons-material";
import AccountTreeRoundedIcon from "@mui/icons-material/AccountTreeRounded";
import FolderRoundedIcon from "@mui/icons-material/FolderRounded";
import PendingActionsRoundedIcon from "@mui/icons-material/PendingActionsRounded";
import LanRoundedIcon from "@mui/icons-material/LanRounded";
import SpaceDashboardRoundedIcon from "@mui/icons-material/SpaceDashboardRounded";
import DashboardCustomizeRoundedIcon from "@mui/icons-material/DashboardCustomizeRounded";
import InfoRoundedIcon from "@mui/icons-material/InfoRounded";
import QuestionAnswerRoundedIcon from "@mui/icons-material/QuestionAnswerRounded";
import ViewListRoundedIcon from "@mui/icons-material/ViewListRounded";

import type { NavCountId } from "./navCounts";
import type { NavFolderId } from "./navFolders";

export type NavItem = {
  /** Route path, matched against `useLocation().pathname` for the active state. */
  to: string;
  /** i18n key. */
  labelKey: string;
  icon: SvgIconComponent;
  /** The folder this screen hangs under in the sidebar — an id from `navFolders`. */
  folder: NavFolderId;
  /** A count shown beside its name (`navCounts.ts`), when it is more than 0. */
  count?: NavCountId;
};

/**
 * Every screen in the sidebar, in one place. The sidebar builds its tree from
 * this rather than repeating a list item per route, so adding a screen is one
 * entry here plus the route in `routes.tsx` and a string in both catalogs.
 * A record's own page (`/projects/:slug`) is a route only, reached from its
 * list.
 *
 * A **function**, for the reason `navFolders` is one: a dev-only entry is a
 * spread gated on `import.meta.env.DEV`.
 */
export const navItems = (): readonly NavItem[] => [
  { to: "/", labelKey: "nav.overview", icon: SpaceDashboardRoundedIcon, folder: "workspace" },
  { to: "/active", labelKey: "nav.active", icon: PendingActionsRoundedIcon, folder: "workspace" },
  // The open questions on ideas, across every project (JSW-53).
  { to: "/waiting", labelKey: "nav.waiting", icon: QuestionAnswerRoundedIcon, folder: "workspace", count: "waiting" },
  { to: "/issues", labelKey: "nav.issues", icon: ViewListRoundedIcon, folder: "workspace" },
  // Every project's jobs and the job kinds (JSW-63).
  { to: "/jobs", labelKey: "nav.jobs", icon: AccountTreeRoundedIcon, folder: "workspace" },
  { to: "/projects", labelKey: "nav.projects", icon: FolderRoundedIcon, folder: "workspace" },
  { to: "/resources", labelKey: "nav.resources", icon: LanRoundedIcon, folder: "workspace" },
  { to: "/about", labelKey: "nav.about", icon: InfoRoundedIcon, folder: "about" },
  // Dev-only: the design gallery.
  ...(import.meta.env.DEV
    ? [{ to: "/dev/design", labelKey: "nav.designSystem", icon: DashboardCustomizeRoundedIcon, folder: "development" }]
    : []),
];

/** The screens filed under one folder, in registration order. */
export const navItemsInFolder = (folder: NavFolderId): readonly NavItem[] =>
  navItems().filter((item) => item.folder === folder);
