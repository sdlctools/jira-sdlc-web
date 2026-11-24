import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import DetailTabs from "./DetailTabs";

const body = (words: string) => <Typography variant="body2">{words}</Typography>;

const TABS = [
  { id: "requirements", label: "Requirements", content: body("The goal, as the human wrote it.") },
  { id: "qa", label: "QA", content: body("How to test it before it lands.") },
  { id: "plans", label: "Plans", content: body("The plans, as cards or a table.") },
  { id: "usage", label: "Token use", content: body("Tokens by role, model or plan.") },
];

const aside = (
  <Stack sx={{ gap: 1, p: 2, border: "1px solid", borderColor: "divider", borderRadius: 1 }}>
    <Typography variant="subtitle2">Done</Typography>
    {body("Branch cf/CFR-1 · landed cf6d5df")}
    {body("נוצר — created Nov 19")}
  </Stack>
);

const gallery: GalleryModule<PatternSectionId> = {
  section: "panels",
  title: "DetailTabs",
  demos: [
    {
      name: "Sections as tabs, the shared summary at the top of the end column (above the tabs when narrow)",
      render: () => <DetailTabs tabs={TABS} aside={aside} asideLabel="Summary" tabsLabel="Sections" testId="gallery-detail-tabs" />,
    },
    {
      name: "Without an aside: the tabs take the whole width",
      render: () => <DetailTabs tabs={TABS.slice(0, 2)} asideLabel="Summary" tabsLabel="Sections" testId="gallery-detail-tabs-plain" />,
    },
  ],
};

export default gallery;
