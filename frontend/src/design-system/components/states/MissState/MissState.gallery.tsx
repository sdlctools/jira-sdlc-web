import type { GalleryModule } from "../../../gallery/types";
import MissState from "./MissState";

const gallery: GalleryModule = {
  section: "states",
  title: "MissState",
  demos: [
    {
      name: "A title, the words and the way back",
      render: () => (
        <MissState title="No such collection" backLabel="Back to the archive" onBack={() => {}} testId="gallery-miss">
          It may have been deleted, or the link is old.
        </MissState>
      ),
    },
    {
      name: "Words only, the way back a link",
      render: () => (
        <MissState backLabel="Back to Projects" backLink={{ href: "#projects" }} testId="gallery-miss-link">
          This project is not here any more.
        </MissState>
      ),
    },
  ],
};

export default gallery;
