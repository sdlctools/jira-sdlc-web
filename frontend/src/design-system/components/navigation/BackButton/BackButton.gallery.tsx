import type { GalleryModule } from "../../../gallery/types";
import BackButton from "./BackButton";

const gallery: GalleryModule = {
  section: "navigation",
  title: "BackButton",
  demos: [
    {
      name: "A button — the arrow flips under RTL (switch the direction)",
      render: () => <BackButton label="Back to the archive" onClick={() => {}} testId="gallery-back" />,
    },
    {
      name: "A link",
      render: () => <BackButton label="Back to the dashboard" link={{ href: "#dashboard" }} testId="gallery-back-link" />,
    },
  ],
};

export default gallery;
