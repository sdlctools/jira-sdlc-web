import type { GalleryModule } from "../../../gallery/types";
import ShareBars from "./ShareBars";

const gallery: GalleryModule = {
  section: "charts",
  title: "ShareBars",
  demos: [
    {
      name: "Shares in series colours",
      render: () => (
        <ShareBars
          label="Issues by project"
          items={[
            { id: "sub", label: "SublimationApp", value: 314, percent: 31.5, slot: 7 },
            { id: "cta", label: "Chess Trainer App", value: 266, percent: 26.7, slot: 1 },
            { id: "jst", label: "Jira SDLC toolkit", value: 264, percent: 26.5, slot: 2 },
            { id: "he", label: "פרויקט בעברית", value: 152, percent: 15.3, slot: 3 },
          ]}
          testId="gallery-share-series"
        />
      ),
    },
    { name: "Plain", render: () => <ShareBars label="Issues by status" items={[{ id: "done", label: "Done", value: 700, percent: 70 }, { id: "todo", label: "To Do", value: 300, percent: 30 }]} testId="gallery-share-plain" /> },
    { name: "Empty", render: () => <ShareBars label="Nothing" items={[]} testId="gallery-share-empty" /> },
  ],
};

export default gallery;
