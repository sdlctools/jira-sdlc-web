import AutoStoriesOutlinedIcon from "@mui/icons-material/AutoStoriesOutlined";
import BiotechOutlinedIcon from "@mui/icons-material/BiotechOutlined";
import SmartToyOutlinedIcon from "@mui/icons-material/SmartToyOutlined";

import type { GalleryModule } from "../../../gallery/types";
import CardGrid from "../CardGrid/CardGrid";
import IconCard from "./IconCard";

const gallery: GalleryModule = {
  section: "cards",
  title: "IconCard",
  demos: [
    {
      name: "Home's cards, in a medium grid",
      render: () => (
        <CardGrid size="medium" testId="gallery-icon-cards">
          <IconCard icon={<SmartToyOutlinedIcon />} label="Dashboard" link={{ href: "#dashboard" }} testId="gallery-icon-card-dashboard" />
          <IconCard icon={<BiotechOutlinedIcon />} label="Reports" link={{ href: "#reports" }} testId="gallery-icon-card-reports" />
          <IconCard icon={<AutoStoriesOutlinedIcon />} label="Archive" link={{ href: "#archive" }} testId="gallery-icon-card-archive" />
        </CardGrid>
      ),
    },
    {
      name: "With a description, as a button",
      render: () => (
        <IconCard
          icon={<AutoStoriesOutlinedIcon />}
          label="Archive"
          description="Past orders, with a table and a page for each one."
          onClick={() => {}}
          testId="gallery-icon-card-desc"
        />
      ),
    },
  ],
};

export default gallery;
