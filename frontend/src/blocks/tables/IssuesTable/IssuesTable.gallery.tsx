import Box from "@mui/material/Box";

import type { GalleryModule } from "../../../design-system/gallery/types";
import type { BlockFamilyId } from "../../families";
import IssuesTable from "./IssuesTable";
import { ISSUES } from "./fixtures";

const gallery: GalleryModule<BlockFamilyId> = {
  section: "tables",
  title: "IssuesTable",
  demos: [
    { name: "Across projects", render: () => <Box sx={{ height: 320, display: "flex" }}><IssuesTable rows={ISSUES} ariaLabel="Issues" testId="gallery-issues-all" /></Box> },
    { name: "Keys open the issue's view", render: () => <Box sx={{ height: 320, display: "flex" }}><IssuesTable rows={ISSUES} issueLink={(r) => ({ href: `#${r.key}` })} ariaLabel="Issues" testId="gallery-issues-view" /></Box> },
    { name: "One project", render: () => <Box sx={{ height: 320, display: "flex" }}><IssuesTable rows={ISSUES.slice(1, 3)} showProject={false} ariaLabel="Issues" testId="gallery-issues-one" /></Box> },
    { name: "Loading", render: () => <IssuesTable rows={[]} loading ariaLabel="Issues" testId="gallery-issues-loading" /> },
    { name: "No match", render: () => <IssuesTable rows={[]} filtered ariaLabel="Issues" testId="gallery-issues-none" /> },
  ],
};

export default gallery;
