import NavigateNextRoundedIcon from "@mui/icons-material/NavigateNextRounded";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import Breadcrumbs from "./Breadcrumbs";

const TREE = [
  { id: "root", label: "All documents" },
  { id: "projects", label: "Projects" },
  { id: "website", label: "Website" },
  { id: "landing", label: "Landing page, hero" },
];

const gallery: GalleryModule = {
  section: "navigation",
  title: "Breadcrumbs",
  demos: [
    {
      name: "A nested folder (click a step to go up)",
      render: () => (
        <WithState initial={TREE.length - 1}>
          {(depth, setDepth) => (
            <Breadcrumbs
              ariaLabel="Folders"
              crumbs={TREE.slice(0, depth).map((step, index) => ({ ...step, onClick: () => setDepth(index) }))}
              current={TREE[depth].label}
              testId="gallery-crumbs"
            />
          )}
        </WithState>
      ),
    },
    {
      name: "At the top — the current place alone",
      render: () => <Breadcrumbs ariaLabel="Folders" crumbs={[]} current="All documents" testId="gallery-crumbs-top" />,
    },
    {
      name: "A chevron separator, the steps as links",
      render: () => (
        <Breadcrumbs
          ariaLabel="Folders"
          separator={<NavigateNextRoundedIcon fontSize="small" sx={{ transform: (theme) => (theme.direction === "rtl" ? "scaleX(-1)" : "none") }} />}
          crumbs={[
            { id: "root", label: "All documents", link: { href: "#root" } },
            { id: "projects", label: "Projects", link: { href: "#projects" } },
          ]}
          current="Quarterly report"
          testId="gallery-crumbs-chevron"
        />
      ),
    },
  ],
};

export default gallery;
